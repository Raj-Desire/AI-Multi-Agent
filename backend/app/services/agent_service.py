"""
Agent Service
Orchestrates tenant-isolated AI agent configuration management, versioning, duplication,
RBAC enforcement, and lifecycle state machines.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import uuid
from fastapi import HTTPException

from app.core.dependencies import TenantContext
from app.agents.configuration import AgentConfiguration, get_default_receptionist_agent, PromptVersionSnapshot
from app.repositories.agent_repository import AgentRepository


def apply_voice_engine_policy(role: str, incoming: str, existing: Optional[str]) -> str:
    """Only a superadmin chooses the voice engine; everyone else keeps the stored value ("managed" for a new agent)."""
    if role == "superadmin":
        return incoming
    return existing or "managed"


def derive_orchestrator_language(children: List[AgentConfiguration]) -> Optional[Dict[str, Any]]:
    """Language setup an Orchestrator needs so it never conflicts with its specialists.

    Same language everywhere -> that language, single-language. Mixed -> multilingual: the most common primary language
    opens the call and every other language the specialists speak is allowed as a secondary."""
    if not children:
        return None
    per_agent = []
    for c in children:
        lang = getattr(c, "language", None)
        primary = (getattr(lang, "primary", None) or getattr(getattr(c, "voice", None), "language", None) or "en")
        extra = list(getattr(lang, "secondary", None) or []) if getattr(lang, "multilingual", False) else []
        per_agent.append((primary, [primary] + [l for l in extra if l != primary]))
    counts: Dict[str, int] = {}
    for primary, _ in per_agent:
        counts[primary] = counts.get(primary, 0) + 1
    primary = max(counts, key=lambda k: counts[k])  # ties keep the first-selected agent's language
    secondary = sorted({l for _, langs in per_agent for l in langs if l != primary})
    return {"primary": primary, "secondary": secondary, "multilingual": bool(secondary)}


async def align_orchestrator_language(agent_repo: AgentRepository, org_id: Optional[str], config: AgentConfiguration) -> None:
    """On save, an Orchestrator takes its language from the specialists it routes to (also fixes ones saved before this
    existed, or saved through the API). A specialist that cannot be loaded is skipped."""
    if not getattr(config, "is_orchestrator", False) or not config.orchestrator_config:
        return
    children = []
    for cid in config.orchestrator_config.child_agent_ids or []:
        try:
            child = await agent_repo.get_by_id(org_id, cid)
        except Exception:
            child = None
        if child:
            children.append(child)
    plan = derive_orchestrator_language(children)
    if not plan:
        return
    config.language.primary = plan["primary"]
    config.language.secondary = plan["secondary"]
    config.language.multilingual = plan["multilingual"]
    if getattr(config, "listen", None) is not None:
        config.listen.language = plan["primary"]


_ENGINE_LABELS = {"aura": "Aura", "cartesia": "Sonic"}


async def align_voice_with_org_plan(org_id: Optional[str], config: AgentConfiguration) -> None:
    """Makes what is saved match what a call will use.

    An organization on its own keys is held to one voice engine. A voice from the other engine used to save fine and
    then be swapped for a default English voice when the call started, so the agent sounded different (and a Gujarati
    greeting was read by an English voice). Such a save is now refused with the reason. The agent's primary language
    follows its voice language, since that is the language the call opens in.
    """
    voice = getattr(config, "voice", None)
    if voice is not None and org_id and org_id != "global":
        try:
            from app.voice_stack.resolver import VoiceCredentialResolver
            from app.voice_stack.registry import is_cartesia_voice
            profile = await VoiceCredentialResolver().resolve(org_id, require_tts=False)
        except Exception:
            profile = None  # no stored plan or a lookup problem: nothing to hold the agent to
        voice_access = getattr(profile, "voice_access", "both") if profile is not None else "both"
        if profile is not None and voice_access in _ENGINE_LABELS:
            chose_sonic = is_cartesia_voice(getattr(voice, "provider", None), getattr(voice, "voice", None))
            if chose_sonic != (voice_access == "cartesia"):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"This organization's voice plan uses {_ENGINE_LABELS[voice_access]} voices only. "
                        f"Choose an {_ENGINE_LABELS[voice_access]} voice, or ask your platform administrator "
                        f"to switch the organization to {'Aura' if chose_sonic else 'Sonic'} voices."
                    ),
                )
        spoken = (getattr(voice, "language", None) or "").split("-")[0].split("_")[0].strip().lower()
        lang_cfg = getattr(config, "language", None)
        if spoken and lang_cfg is not None:
            lang_cfg.primary = spoken
            lang_cfg.secondary = [c for c in (lang_cfg.secondary or []) if c != spoken]


class AgentService:
    def __init__(self, agent_repo: Optional[AgentRepository] = None):
        self.agent_repo = agent_repo or AgentRepository()

    async def get_or_create_primary_agent(self, ctx: TenantContext) -> AgentConfiguration:
        """Fetches the primary agent for the tenant or returns the default global Receptionist."""
        existing = await self.agent_repo.get_by_org(ctx.organization_id)
        if existing:
            return existing
        global_agent = await self.agent_repo.get_by_id("global", "agt_receptionist_default")
        return global_agent or get_default_receptionist_agent(organization_id=ctx.organization_id)

    async def get_agent_by_id(self, ctx: TenantContext, agent_id: str) -> AgentConfiguration:
        """Retrieves a specific agent with strict tenant isolation or global platform availability."""
        agent = await self.agent_repo.get_by_id(ctx.organization_id, agent_id)
        if not agent:
            # Check default aliases
            if agent_id in ["default", "agt_receptionist_default"]:
                return await self.get_or_create_primary_agent(ctx)
            raise HTTPException(status_code=404, detail=f"AI Agent '{agent_id}' not found for this organization.")

        # Ensure that if it's an organization agent, caller belongs to that organization
        if agent.scope == "ORGANIZATION" and agent.organization_id != ctx.organization_id and ctx.role != "superadmin":
            raise HTTPException(status_code=404, detail="AI Agent not found for this organization.")

        return agent

    async def list_agents(self, ctx: TenantContext) -> List[AgentConfiguration]:
        """Lists all agents available to the caller's organization (org-scoped + platform defaults)."""
        return await self.agent_repo.list_by_org(ctx.organization_id, include_global=True)

    async def get_available_agents(self, ctx: TenantContext) -> Dict[str, List[AgentConfiguration]]:
        """Returns clean grouped dict of active agents for call selection: { 'my_agents': [...], 'default_agents': [...] }."""
        return await self.agent_repo.get_available_for_org(ctx.organization_id)

    async def create_agent(self, ctx: TenantContext, config: AgentConfiguration) -> AgentConfiguration:
        """Creates a new AI Agent, strictly enforcing scope, RBAC permissions, and duplicate name prevention."""
        org_id = "global" if config.scope == "GLOBAL" else ctx.organization_id
        target_name = (config.name or "").strip()

        # Prevent duplicate agent names in the same organization (case-insensitive)
        if target_name:
            existing_agents = await self.agent_repo.list_by_org(org_id, include_global=False)
            for ag in existing_agents:
                if ag.name and ag.name.strip().lower() == target_name.lower():
                    if getattr(ag, "status", "ACTIVE").upper() != "DELETED":
                        raise HTTPException(
                            status_code=400,
                            detail=f"An agent named '{target_name}' already exists in your organization. Please choose a unique name."
                        )

        if not config.agent_id:
            config.agent_id = f"agt_{uuid.uuid4().hex[:10]}"

        if config.scope == "GLOBAL":
            if ctx.role != "superadmin":
                raise HTTPException(
                    status_code=403,
                    detail="Only platform SuperAdmins have permission to create GLOBAL default agents."
                )
            config.organization_id = "global"
        else:
            config.scope = "ORGANIZATION"
            config.organization_id = ctx.organization_id

        await align_voice_with_org_plan(org_id, config)
        await align_orchestrator_language(self.agent_repo, org_id, config)
        config.voice_engine = apply_voice_engine_policy(ctx.role, config.voice_engine, None)
        config.owner_user_id = ctx.user_id
        config.created_by = ctx.user_id
        config.updated_by = ctx.user_id
        config.version = 1
        config.created_at = datetime.now(timezone.utc)
        config.updated_at = datetime.now(timezone.utc)

        return await self.agent_repo.save(config)

    async def update_agent(
        self,
        ctx: TenantContext,
        agent_id: str,
        payload: AgentConfiguration
    ) -> AgentConfiguration:
        """
        Updates an existing AI Agent and increments the version.
        Prevents organization users from modifying Global agents directly.
        """
        existing = await self.get_agent_by_id(ctx, agent_id)

        # RBAC Check: Global agents can only be updated by SuperAdmin
        if existing.scope == "GLOBAL":
            if ctx.role != "superadmin":
                raise HTTPException(
                    status_code=403,
                    detail="Global platform agents cannot be modified directly. Please duplicate the agent to customize it for your organization."
                )

        # RBAC Check: Org agents can only be edited by Admins / SuperAdmins in that tenant
        if existing.scope == "ORGANIZATION":
            if ctx.role not in ["admin", "superadmin"] and existing.owner_user_id != ctx.user_id:
                raise HTTPException(
                    status_code=403,
                    detail="You do not have permission to modify this organization agent."
                )

        # Prevent duplicate agent names when updating name
        target_name = (payload.name or "").strip()
        if target_name:
            existing_agents = await self.agent_repo.list_by_org(existing.organization_id or ctx.organization_id, include_global=False)
            for ag in existing_agents:
                if ag.agent_id != agent_id and ag.name and ag.name.strip().lower() == target_name.lower():
                    if getattr(ag, "status", "ACTIVE").upper() != "DELETED":
                        raise HTTPException(
                            status_code=400,
                            detail=f"An agent named '{target_name}' already exists in your organization. Please choose a unique name."
                        )

        payload.agent_id = agent_id
        payload.organization_id = existing.organization_id
        payload.scope = existing.scope
        await align_voice_with_org_plan(existing.organization_id or ctx.organization_id, payload)
        await align_orchestrator_language(self.agent_repo, existing.organization_id or ctx.organization_id, payload)
        payload.voice_engine = apply_voice_engine_policy(ctx.role, payload.voice_engine, existing.voice_engine)
        return await self.agent_repo.update(
            agent_id=agent_id,
            organization_id=existing.organization_id or ctx.organization_id,
            updated_config=payload,
            updated_by=ctx.user_id
        )

    async def save_agent(self, ctx: TenantContext, config: AgentConfiguration) -> AgentConfiguration:
        """Saves or updates an agent configuration for the tenant organization."""
        config.organization_id = ctx.organization_id
        if config.scope == "GLOBAL" and ctx.role != "superadmin":
            config.scope = "ORGANIZATION"
        existing = await self.agent_repo.get_by_id(ctx.organization_id, config.agent_id)
        if existing and existing.scope != "GLOBAL":
            return await self.update_agent(ctx, config.agent_id, config)
        return await self.create_agent(ctx, config)

    async def duplicate_agent(self, ctx: TenantContext, agent_id: str) -> AgentConfiguration:
        """Duplicates an agent into the caller's organization as an editable private copy."""
        # Validate source agent exists and is accessible
        source = await self.get_agent_by_id(ctx, agent_id)
        return await self.agent_repo.duplicate(
            agent_id=source.agent_id,
            source_org_id=source.organization_id or "global",
            target_org_id=ctx.organization_id,
            user_id=ctx.user_id
        )

    async def set_status(self, ctx: TenantContext, agent_id: str, status: str) -> AgentConfiguration:
        """Activates, deactivates, or archives an agent with RBAC checks."""
        existing = await self.get_agent_by_id(ctx, agent_id)
        if existing.scope == "GLOBAL" and ctx.role != "superadmin":
            raise HTTPException(status_code=403, detail="Only SuperAdmins can change status of Global agents.")

        if ctx.role not in ["admin", "superadmin"] and existing.owner_user_id != ctx.user_id:
            raise HTTPException(status_code=403, detail="Permission denied to change agent status.")

        return await self.agent_repo.set_status(
            agent_id=agent_id,
            organization_id=existing.organization_id or ctx.organization_id,
            status=status,
            updated_by=ctx.user_id
        )

    async def delete_agent(self, ctx: TenantContext, agent_id: str) -> bool:
        """Permanently deletes a custom agent with strict tenant isolation and RBAC checks."""
        existing = await self.get_agent_by_id(ctx, agent_id)
        if existing.scope == "GLOBAL":
            if ctx.role != "superadmin":
                raise HTTPException(
                    status_code=403,
                    detail="Global platform default templates cannot be deleted."
                )
            if existing.agent_id in ["agt_receptionist_default", "agt_marketing_outbound"]:
                raise HTTPException(
                    status_code=400,
                    detail="Core system default templates cannot be deleted."
                )

        if existing.scope == "ORGANIZATION":
            if ctx.role not in ["admin", "superadmin"] and existing.owner_user_id != ctx.user_id:
                raise HTTPException(
                    status_code=403,
                    detail="You do not have permission to delete this agent."
                )

        return await self.agent_repo.delete(
            organization_id=existing.organization_id or ctx.organization_id,
            agent_id=agent_id
        )

    async def list_agent_versions(self, ctx: TenantContext, agent_id: str) -> List[PromptVersionSnapshot]:
        """Lists historical snapshots for an agent within the tenant boundary."""
        # Validate existence & tenant access
        agent = await self.get_agent_by_id(ctx, agent_id)
        return await self.agent_repo.list_versions(agent.organization_id or ctx.organization_id, agent_id)

    async def rollback_agent_version(self, ctx: TenantContext, agent_id: str, target_version: int) -> AgentConfiguration:
        """Rolls back an agent to a specified previous version with RBAC checks."""
        agent = await self.get_agent_by_id(ctx, agent_id)
        if agent.scope == "GLOBAL" and ctx.role != "superadmin":
            raise HTTPException(status_code=403, detail="Only SuperAdmins can roll back Global platform templates.")
        if agent.scope == "ORGANIZATION" and ctx.role not in ["admin", "superadmin"] and agent.owner_user_id != ctx.user_id:
            raise HTTPException(status_code=403, detail="Permission denied to rollback this organization agent.")

        return await self.agent_repo.rollback_version(
            organization_id=agent.organization_id or ctx.organization_id,
            agent_id=agent_id,
            target_version=target_version,
            rollback_by=ctx.user_id
        )
