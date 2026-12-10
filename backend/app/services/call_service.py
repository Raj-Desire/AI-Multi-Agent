import asyncio
import logging
from datetime import datetime, timezone
import uuid
import xml.sax.saxutils as saxutils
from typing import List, Dict, Any, Optional
from fastapi import HTTPException
from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException
from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant
from twilio.twiml.voice_response import VoiceResponse, Dial, Connect, Stream
import os
from app.voice.duration_policy import twilio_backstop_seconds
from app.core.dependencies import TenantContext
from app.core.security import decrypt_token
from app.models.call import Call
from app.repositories.twilio_repository import TwilioRepository
from app.repositories.call_repository import CallRepository
from app.repositories.agent_repository import AgentRepository
from app.agents.configuration import AgentConfiguration
from app.telephony import compliance, registry as telephony
from app.telephony.types import PlaceCallRequest, TelephonyError

logger = logging.getLogger(__name__)


def normalize_phone_number(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    cleaned = str(value).strip()
    if cleaned.startswith("+"):
        return "+" + "".join(c for c in cleaned[1:] if c.isdigit())
    digits = "".join(c for c in cleaned if c.isdigit())
    return f"+{digits}" if digits else None

class CallService:
    def __init__(
        self,
        twilio_repo: TwilioRepository,
        call_repo: CallRepository,
        agent_repo: Optional[AgentRepository] = None
    ):
        self.twilio_repo = twilio_repo
        self.call_repo = call_repo
        self.agent_repo = agent_repo or AgentRepository()

    async def make_call(
        self,
        ctx: TenantContext,
        to_number: str,
        from_number: Optional[str] = None,
        prompt: Optional[str] = None,
        agent_id: Optional[str] = None,
        prospect_id: Optional[str] = None,
        campaign_id: Optional[str] = None,
        ring_timeout_seconds: Optional[int] = None
    ) -> Call:
        # An Economy organization without its own language model settings never places a call (no fallback to Standard)
        from app.voice_stack.client_factory import ensure_org_may_place_calls
        await ensure_org_may_place_calls(ctx.organization_id)

        # 1. Strict Backend DNC Enforcement
        from app.services.prospect_service import ProspectService
        from app.repositories.prospect_repository import ProspectRepository
        prospect_repo = ProspectRepository()
        # 1. Organization Credit Authorization Check
        from app.services.credit_service import credit_service
        auth_check = await credit_service.check_call_authorization(ctx.organization_id)
        if not auth_check.get("allowed", True):
            raise HTTPException(
                status_code=402,
                detail=auth_check.get("reason", "Organization has exhausted available call credits. Please top up your subscription minutes.")
            )

        prospect_svc = ProspectService(prospect_repo, self.call_repo)

        if await prospect_svc.is_dnc_blocked(ctx.organization_id, to_number):
            raise HTTPException(
                status_code=400,
                detail="Call blocked: This recipient is registered on your Do Not Contact (DNC) list."
            )

        # Campaign (promotional) calls to India are only allowed within India's permitted calling hours
        if campaign_id:
            allowed, reason = compliance.check_destination_allowed(to_number)
            if not allowed:
                raise HTTPException(status_code=400, detail=reason)

        # Lookup prospect if not explicitly provided
        matched_prospect = None
        if prospect_id:
            matched_prospect = await prospect_repo.get_by_id(ctx.organization_id, prospect_id)
        else:
            matched_prospect = await prospect_svc.get_prospect_by_phone(ctx.organization_id, to_number)

        resolved_prospect_id = matched_prospect.id if matched_prospect else prospect_id

        try:
            # A platform operator ("both" market) picks the provider by the number it calls from
            provider = (await telephony.provider_for_number(ctx.organization_id, from_number)) if from_number \
                else await telephony.provider_for_org(ctx.organization_id)
        except TelephonyError as te:
            raise HTTPException(status_code=400, detail=te.public_message)
        tw_cfg = await telephony.load_config_for(provider.name, ctx.organization_id)
        if not tw_cfg:
            raise HTTPException(
                status_code=400,
                detail="Telephony is not configured for this organization. Please complete your telephony settings first."
            )

        # Parse available phone numbers
        available_numbers = [n.strip() for n in tw_cfg.phone_number.split(",") if n.strip()]
        if not available_numbers:
            raise HTTPException(status_code=400, detail="No valid phone numbers configured.")

        if from_number:
            _d = lambda n: "".join(c for c in (n or "") if c.isdigit())
            if _d(from_number) not in {_d(n) for n in available_numbers}:
                raise HTTPException(status_code=400, detail="The selected caller number does not belong to your organization.")
        selected_from = (from_number or available_numbers[0]).strip()

        # Resolve selected AI Agent or fallback to primary/default
        resolved_agent_id = agent_id or tw_cfg.default_agent_id or "agt_receptionist_default"
        agent_config = await self.agent_repo.get_by_id(ctx.organization_id, resolved_agent_id)
        if not agent_config:
            agent_config = await self.agent_repo.get_by_id("global", "agt_receptionist_default")

        # Render the greeting now, while the phone rings, so it can play the moment the customer answers.
        # (The gateway only names the prospect in the greeting for campaign calls, so the key has to match that.)
        from app.voice.greeting_cache import greeting_audio_cache
        from app.agents.contact_name import contact_name_for_call
        greeting_audio_cache.prewarm(
            agent_config,
            prospect_name=contact_name_for_call(
                getattr(agent_config, "speak_contact_name", None),
                matched_prospect,
                (getattr(matched_prospect, "full_name", "") or "") if matched_prospect else "",
                is_campaign=bool(campaign_id and resolved_prospect_id and matched_prospect),
            ),
            direction="outbound",
            org_id=ctx.organization_id,
        )

        agent_snapshot = agent_config.model_dump(mode="json") if agent_config else None
        agent_name = agent_config.name if agent_config else "AI Receptionist"
        agent_version = agent_config.version if agent_config else 1
        agent_scope = agent_config.scope if agent_config else "ORGANIZATION"

        # Public URLs the provider will call back (Env var takes priority over DB for multi-environment support)
        base_url = (os.getenv("PUBLIC_BASE_URL") or getattr(tw_cfg, "public_base_url", None) or "").strip().rstrip("/")
        ws_base = base_url.replace("http://", "ws://").replace("https://", "wss://") if base_url else "wss://localhost:8000"
        stream_url = f"{ws_base}/api/v1{provider.stream_path}"
        from app.core.webhook_security import create_stream_token
        stream_token = create_stream_token(ctx.organization_id, resolved_agent_id, "outbound")

        # Status callback URL for accurate PSTN status tracking (busy, no-answer, failed, completed)
        status_callback_params = []
        if campaign_id:
            status_callback_params.append(f"campaign_id={campaign_id}")
        if resolved_prospect_id:
            status_callback_params.append(f"prospect_id={resolved_prospect_id}")
        if ctx.organization_id:
            status_callback_params.append(f"organization_id={ctx.organization_id}")

        query_str = f"?{'&'.join(status_callback_params)}" if status_callback_params else ""
        reachable = bool(base_url) and not ("localhost" in base_url or "127.0.0.1" in base_url)
        status_callback_url = f"{base_url}{provider.status_callback_path}{query_str}" if reachable else None
        amd_callback_url = f"{base_url}{provider.amd_callback_path}" if reachable else None

        # Hard cap at the provider as a safety net (see duration_policy): if our server ever loses the call, the
        # provider still ends it just after the agent's maximum duration, or earlier when the credits run out.
        credit_cap = None
        if auth_check.get("is_credit_enforced") and auth_check.get("credit_exhausted_action") == "block":
            credit_cap = int(auth_check.get("remaining_seconds", 14400))
        agent_max = getattr(getattr(agent_config, "runtime", None), "maximum_call_duration", None) or 300

        try:
            placed = await provider.place_call(PlaceCallRequest(
                organization_id=ctx.organization_id,
                to_number=to_number,
                from_number=selected_from,
                stream_url=stream_url,
                stream_params={
                    "stream_token": stream_token,
                    "organization_id": ctx.organization_id,
                    "agent_id": resolved_agent_id,
                    "direction": "outbound",
                    "from": selected_from,
                    "to": to_number,
                    "user_id": ctx.user_id,
                    "prospect_id": resolved_prospect_id or "",
                    "campaign_id": campaign_id or "",
                },
                public_base_url=base_url,
                status_callback_url=status_callback_url,
                amd_callback_url=amd_callback_url,
                ring_timeout_seconds=ring_timeout_seconds,
                time_limit_seconds=twilio_backstop_seconds(agent_max, credit_cap),
            ))
        except TelephonyError as te:
            raise HTTPException(status_code=400, detail=te.public_message)
        real_call_sid = placed.call_id
        status = placed.status or "initiated"
        duration = placed.duration

        call = Call(
            id=f"cal_{uuid.uuid4().hex[:12]}",
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            prospect_id=resolved_prospect_id,
            campaign_id=campaign_id,
            twilio_configuration_id=tw_cfg.id,
            call_sid=real_call_sid,
            provider=provider.name,
            from_number=selected_from,
            to_number=to_number,
            duration=duration,
            prompt=prompt.strip() if prompt else (agent_config.greeting if agent_config else None),
            status=status,
            agent_id=resolved_agent_id,
            agent_version=agent_version,
            agent_name=agent_name,
            agent_scope=agent_scope,
            agent_config_snapshot=agent_snapshot,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        saved_call = await self.call_repo.save(call)

        # Sync Prospect stats
        if resolved_prospect_id:
            try:
                await prospect_svc.record_call_outcome(
                    organization_id=ctx.organization_id,
                    phone_number=to_number,
                    call_id=saved_call.id,
                    duration=duration,
                    outcome="connected" if duration > 0 else "initiated",
                    is_success=True
                )
            except Exception as pe:
                print(f"[CallService Warning] Failed to update prospect metrics: {pe}")

        return saved_call

    async def generate_voice_token(self, ctx: TenantContext, req_base_url: str = "") -> Dict[str, Any]:
        tw_cfg = await self.twilio_repo.get_by_org(ctx.organization_id)
        if not tw_cfg:
            raise HTTPException(status_code=400, detail="Twilio is not configured. Please configure your Account SID and Auth Token in settings.")
        
        auth_token = decrypt_token(tw_cfg.encrypted_auth_token)
        api_key_secret = decrypt_token(tw_cfg.encrypted_api_key_secret) if tw_cfg.encrypted_api_key_secret else None

        # Allow TWIML_APP_SID from environment to override DB for multi-environment support (e.g. Local vs Azure)
        effective_twiml_app_sid = (os.getenv("TWIML_APP_SID") or tw_cfg.twiml_app_sid or "").strip()
        if not effective_twiml_app_sid:
            raise HTTPException(status_code=400, detail="TwiML App SID is missing. Please add it in Twilio Settings or set TWIML_APP_SID in .env.")
        from app.services.twilio_service import PROTECTED_TWIML_APP_SIDS
        if effective_twiml_app_sid in PROTECTED_TWIML_APP_SIDS:
            raise HTTPException(
                status_code=400,
                detail=f"TwiML App SID '{effective_twiml_app_sid}' belongs to a separate application and cannot be used here."
            )
        if not tw_cfg.api_key_sid or not api_key_secret:
            raise HTTPException(status_code=400, detail="Twilio API Key SID & Secret are required for WebRTC browser calling. Add them in Twilio Settings.")

        # Auto-sync of the TwiML App voice URL is OPT-IN (TWIML_APP_AUTO_SYNC=true). A Twilio account can be shared by
        # several projects; silently rewriting the app's URL would break whichever project actually owns it.
        effective_base_url = (os.getenv("PUBLIC_BASE_URL") or tw_cfg.public_base_url or req_base_url or "").strip().rstrip("/")
        auto_sync = (os.getenv("TWIML_APP_AUTO_SYNC") or "").strip().lower() == "true"
        if auto_sync and effective_base_url and not ("localhost" in effective_base_url or "127.0.0.1" in effective_base_url):
            expected_url = f"{effective_base_url}/api/v1/twilio/voice/twiml"
            try:
                def _sync_url():
                    client = Client(tw_cfg.account_sid, auth_token)
                    app = client.applications(effective_twiml_app_sid).fetch()
                    if not app.voice_url or "/api/v1/twilio/voice/twiml" not in app.voice_url:
                        client.applications(effective_twiml_app_sid).update(
                            voice_url=expected_url,
                            voice_method="POST",
                            voice_fallback_url=expected_url,
                            voice_fallback_method="POST"
                        )
                await asyncio.to_thread(_sync_url)
            except Exception as e:
                print(f"[CallService Warning] Could not auto-sync TwiML App URL: {e}")

        identity = f"caller_{ctx.user_id}"
        
        access_token = AccessToken(
            account_sid=tw_cfg.account_sid,
            signing_key_sid=tw_cfg.api_key_sid,
            secret=api_key_secret,
            identity=identity,
            ttl=3600
        )
        
        voice_grant = VoiceGrant(
            outgoing_application_sid=effective_twiml_app_sid,
            outgoing_application_params={"userId": ctx.user_id},
            incoming_allow=False
        )
        access_token.add_grant(voice_grant)
        
        first_number = tw_cfg.phone_number.split(",")[0].strip() if tw_cfg.phone_number else ""

        return {
            "token": access_token.to_jwt(),
            "identity": identity,
            "from_number": first_number,
            "caller_number": first_number
        }

    async def build_twiml_response(
        self,
        to: Optional[str],
        caller_id_override: Optional[str] = None,
        user_id: Optional[str] = None,
        from_caller: Optional[str] = None,
        called_number: Optional[str] = None,
        call_sid: Optional[str] = None,
        agent_id: Optional[str] = None
    ) -> str:
        response = VoiceResponse()

        # Resolve organization_id and user_id
        org_id = "default"
        resolved_user_id = user_id or "system"
        if user_id and user_id != "default":
            from app.repositories.user_repository import UserRepository
            user = await UserRepository.get_by_id(user_id)
            if user:
                org_id = user.get("organization_id") or user_id
                resolved_user_id = user["id"]
            else:
                org_id = user_id

        tw_cfg = await self.twilio_repo.get_by_org(org_id)
        
        # If not found by user's org, try resolving via caller_id_override or from_caller or called_number
        if not tw_cfg:
            for num in [caller_id_override, from_caller, called_number, to]:
                if num:
                    tw_cfg = await self.twilio_repo.get_by_phone_number(num)
                    if tw_cfg:
                        org_id = tw_cfg.organization_id
                        break
        
        # Single-tenant fallback ONLY: with several tenants, "the first configuration" belongs to a random one, so a
        # request that matches nobody must not be handed another tenant's Twilio account, agent and credits.
        if not tw_cfg:
            all_configs = await self.twilio_repo.list_all()
            if len(all_configs) == 1:
                tw_cfg = all_configs[0]
                org_id = tw_cfg.organization_id

        # Determine if this is an Inbound call from an external phone or an Outbound call from WebRTC browser
        is_inbound = False
        target_twilio_number = called_number or to
        
        if user_id:
            is_inbound = False
        elif tw_cfg and tw_cfg.phone_number:
            configured_numbers = [n.strip() for n in tw_cfg.phone_number.split(",") if n.strip()]
            if target_twilio_number and any(target_twilio_number.replace("+", "") == n.replace("+", "") for n in configured_numbers):
                is_inbound = True

        # Resolve target Agent for the call
        selected_agent_id = agent_id
        if is_inbound and tw_cfg:
            # Check per-number agent assignment
            if tw_cfg.inbound_agent_mapping and target_twilio_number:
                for num_key, mapped_agent_id in tw_cfg.inbound_agent_mapping.items():
                    if num_key and target_twilio_number.replace("+", "") == num_key.replace("+", ""):
                        selected_agent_id = mapped_agent_id
                        break
            if not selected_agent_id:
                selected_agent_id = getattr(tw_cfg, "default_agent_id", None) or "agt_receptionist_default"
        elif not selected_agent_id:
            selected_agent_id = getattr(tw_cfg, "default_agent_id", None) or "agt_receptionist_default"

        # Resolve Agent Config & Snapshot
        agent_config = await self.agent_repo.get_by_id(org_id, selected_agent_id)
        if not agent_config:
            agent_config = await self.agent_repo.get_by_id("global", "agt_receptionist_default")

        agent_snapshot = agent_config.model_dump(mode="json") if agent_config else None
        agent_name = agent_config.name if agent_config else "AI Receptionist"
        agent_version = agent_config.version if agent_config else 1
        agent_scope = agent_config.scope if agent_config else "ORGANIZATION"

        # Register the call history log dynamically if call_sid is present
        if call_sid:
            existing = await self.call_repo.get_by_call_sid(call_sid)
            if not existing:
                cfg_first_num = tw_cfg.phone_number.split(",")[0].strip() if (tw_cfg and tw_cfg.phone_number) else ""
                selected_from = caller_id_override or from_caller or cfg_first_num or "WebRTC Softphone"
                selected_to = to or called_number or ""
                effective_org = tw_cfg.organization_id if tw_cfg else org_id
                cfg_id = tw_cfg.id if tw_cfg else ""

                # If this is a direct WebRTC browser call (not inbound AI and not explicitly assigned an agent), mark as simple direct call
                record_agent_id = selected_agent_id if is_inbound else None
                record_agent_name = agent_name if is_inbound else None
                record_agent_version = agent_version if is_inbound else None
                record_agent_scope = agent_scope if is_inbound else None
                record_agent_snapshot = agent_snapshot if is_inbound else None

                new_call = Call(
                    id=f"cal_{uuid.uuid4().hex[:12]}",
                    organization_id=effective_org,
                    user_id=resolved_user_id,
                    twilio_configuration_id=cfg_id,
                    call_sid=call_sid,
                    from_number=selected_from,
                    to_number=selected_to,
                    duration=0,
                    prompt="Direct WebRTC Call" if not is_inbound else f"Agent: {agent_name} (v{agent_version})",
                    status="in-progress",
                    agent_id=record_agent_id,
                    agent_version=record_agent_version,
                    agent_name=record_agent_name,
                    agent_scope=record_agent_scope,
                    agent_config_snapshot=record_agent_snapshot,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc)
                )
                await self.call_repo.save(new_call)

        if is_inbound and tw_cfg:
            # Determine Inbound Forward Destination
            forward_mode = getattr(tw_cfg, "inbound_forward_mode", "global") or "global"
            forward_global = getattr(tw_cfg, "inbound_forward_global_number", None)
            forward_mapping = getattr(tw_cfg, "inbound_forward_mapping", {}) or {}

            target_forward_number = None

            if forward_mode == "per_number":
                # Look up matching number in the per-number mapping table
                for tw_num, fwd_num in forward_mapping.items():
                    if tw_num and target_twilio_number and (tw_num.replace("+", "") == target_twilio_number.replace("+", "")):
                        target_forward_number = fwd_num
                        break
                if not target_forward_number:
                    target_forward_number = forward_global
            if forward_mode == "disabled":
                response.say("Thank you for calling. Inbound calling is currently disabled.")
                response.hangup()
                return str(response)

            if target_forward_number and forward_mode != "ai_agent":
                fwd_destination = normalize_phone_number(target_forward_number)
                fwd_caller_id = normalize_phone_number(from_caller) or normalize_phone_number(target_twilio_number)
                print(f"[Twilio Inbound] Forwarding call from {from_caller} on {target_twilio_number} -> {fwd_destination}")
                
                dial = Dial(caller_id=fwd_caller_id, answer_on_bridge=True, timeout=30)
                dial.number(fwd_destination)
                response.append(dial)
                return str(response)

            # An Economy organization without its own language model settings: end the call at once, no agent, no speech
            from app.voice_stack.client_factory import org_economy_blocked_reason
            if await org_economy_blocked_reason(tw_cfg.organization_id):
                logger.warning("[Twilio Inbound AI] Voice plan setup incomplete for this organization; ending the call")
                response.hangup()
                return str(response)

            # Inbound Real-Time AI Agent Answering (Env var takes priority over DB)
            base_url = (os.getenv("PUBLIC_BASE_URL") or getattr(tw_cfg, "public_base_url", None) or "").strip().rstrip("/")
            ws_base = base_url.replace("http://", "ws://").replace("https://", "wss://") if base_url else "wss://localhost:8000"
            stream_url = f"{ws_base}/api/v1/voice/stream"
            print(f"[Twilio Inbound AI] Connecting inbound caller {from_caller} to AI Voice Stream ({agent_name}): {stream_url}")

            connect = Connect()
            stream = Stream(url=stream_url)
            from app.core.webhook_security import create_stream_token
            stream.parameter(name="stream_token", value=create_stream_token(tw_cfg.organization_id, selected_agent_id, "inbound"))
            stream.parameter(name="organization_id", value=tw_cfg.organization_id)
            stream.parameter(name="agent_id", value=selected_agent_id)
            stream.parameter(name="direction", value="inbound")
            stream.parameter(name="from", value=from_caller or "")
            stream.parameter(name="to", value=target_twilio_number or "")
            connect.append(stream)
            response.append(connect)
            return str(response)

        # Standard Outbound / Browser WebRTC Call Handling
        caller_number_default = tw_cfg.phone_number.split(",")[0].strip() if (tw_cfg and tw_cfg.phone_number) else None
        caller_id = normalize_phone_number(caller_id_override or caller_number_default)
        destination = normalize_phone_number(to)

        print(f"[Twilio Outbound WebRTC] destination='{destination}', caller_id='{caller_id}'")

        if not destination:
            print("[Twilio TwiML Error] Destination number missing.")
            response.say("Destination phone number is invalid or missing.")
            response.hangup()
            return str(response)

        if not caller_id:
            print("[Twilio TwiML Error] Caller ID missing.")
            response.say("Caller ID phone number is not configured in Twilio settings.")
            response.hangup()
            return str(response)

        dial = Dial(caller_id=caller_id, answer_on_bridge=True)
        dial.number(destination)
        response.append(dial)

        return str(response)

    async def list_calls(self, ctx: TenantContext, call_type: Optional[str] = None, light: bool = False) -> List[Call]:
        """Call history for the organization.

        light=True returns summary rows only (no transcript / agent snapshot / analytics) and must be used for
        tables; those objects are read-only views and are never written back.
        """
        try:
            lister = self.call_repo.list_summaries_by_org if light else self.call_repo.list_by_org
            calls = await lister(ctx.organization_id, call_type=call_type)
            if not calls and ctx.user_id and ctx.user_id != ctx.organization_id:
                calls = await lister(ctx.user_id, call_type=call_type)

            await self._sync_unfinished_calls_from_twilio(ctx, calls, light=light)
            return calls
        except Exception as e:
            print(f"[CallService Error] list_calls: {e}")
            return []

    async def _sync_unfinished_calls_from_twilio(self, ctx: TenantContext, calls: List[Call], light: bool = False) -> None:
        """Refreshes status/duration of Twilio calls that look unfinished by asking Twilio, and persists ONLY the calls
        that actually changed (previously every listed call was re-written on every request)."""
        finished = {"completed", "failed", "busy", "no-answer", "canceled"}
        now = datetime.now(timezone.utc)

        def _recent(c: Call) -> bool:
            created = c.created_at if c.created_at.tzinfo else c.created_at.replace(tzinfo=timezone.utc)
            return (now - created).total_seconds() < 6 * 3600

        pending = [c for c in calls if c.call_sid and (c.provider or "twilio") == "twilio" and (c.status or "") not in finished and _recent(c)][:10]
        if not pending:
            return

        tw_cfg = await self.twilio_repo.get_by_org(ctx.organization_id)
        if not tw_cfg and ctx.user_id:
            tw_cfg = await self.twilio_repo.get_by_org(ctx.user_id)
        if not tw_cfg or not tw_cfg.encrypted_auth_token:
            return

        def _fetch_updates():
            updates = []
            try:
                client = Client(tw_cfg.account_sid, decrypt_token(tw_cfg.encrypted_auth_token))
            except Exception as ex:
                print(f"[CallService Warning] twilio client: {ex}")
                return updates
            for c in pending:
                try:
                    tw = client.calls(c.call_sid).fetch()
                    new_status = tw.status or c.status
                    new_duration = int(tw.duration) if tw.duration and str(tw.duration).isdigit() else c.duration
                    if new_status != c.status or new_duration != c.duration:
                        updates.append((c, new_status, new_duration))
                except Exception:
                    pass
            return updates

        for c, new_status, new_duration in await asyncio.to_thread(_fetch_updates):
            c.status = new_status
            c.duration = new_duration
            try:
                # Summary rows must never be saved (that would overwrite the stored transcript); patch the full record
                target = (await self.call_repo.get_by_id(c.id)) if light else c
                if target:
                    target.status = new_status
                    target.duration = new_duration
                    await self.call_repo.save(target)
            except Exception:
                pass
