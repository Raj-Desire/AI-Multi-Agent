from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class KeySlot(BaseModel):
    encrypted_api_key: str = ""
    key_hint: str = ""
    source: Literal["own", "imported"] = "own"
    imported_at: Optional[datetime] = None
    status: Literal["unverified", "valid", "invalid"] = "unverified"
    last_verified_at: Optional[datetime] = None


DEFAULT_LLM_API_VERSION = "2024-08-01-preview"


class LlmSlot(BaseModel):
    """The organization's own language model settings (used only by the Economy plan). The key is stored encrypted."""

    endpoint: str = ""
    encrypted_api_key: str = ""
    key_hint: str = ""
    deployment: str = ""
    api_version: str = DEFAULT_LLM_API_VERSION
    status: Literal["unverified", "valid", "invalid"] = "unverified"
    last_verified_at: Optional[datetime] = None

    @property
    def configured(self) -> bool:
        return bool(self.endpoint and self.encrypted_api_key and self.deployment)


StackPreset = Literal["standard", "economy", "indic", "custom"]


class SttPart(BaseModel):
    """Speech-to-text provider. "default" is the platform's existing engine (unchanged behavior)."""

    provider: Literal["default", "sarvam"] = "default"
    model: str = ""
    language: str = ""
    # Silence (ms) that ends the caller's turn on the Indic provider; 0 = platform default. Lower = faster replies,
    # but a caller's mid-sentence pause may split the turn.
    silence_ms: int = Field(0, ge=0, le=2000)


class LlmPart(BaseModel):
    """Language model provider. "azure" uses the organization's own LlmSlot (unchanged behavior)."""

    provider: Literal["azure", "sarvam"] = "azure"
    model: str = ""


class TtsPart(BaseModel):
    """Text-to-speech provider. "default" uses the agent's own Aura/Cartesia voice (unchanged behavior)."""

    provider: Literal["default", "sarvam"] = "default"
    model: str = ""
    voice: str = ""
    language: str = ""


class VoiceStack(BaseModel):
    """Per-organization choice of provider for each part of the Economy pipeline.

    With every part on its default the organization behaves exactly as it did before this setting existed."""

    preset: StackPreset = "custom"
    stt: SttPart = Field(default_factory=SttPart)
    llm: LlmPart = Field(default_factory=LlmPart)
    tts: TtsPart = Field(default_factory=TtsPart)

    @property
    def uses_indic(self) -> bool:
        return "sarvam" in (self.stt.provider, self.llm.provider, self.tts.provider)

    @model_validator(mode="after")
    def _silence_range(self):
        if self.stt.silence_ms and self.stt.silence_ms < 100:
            raise ValueError("Silence must be 0 (default) or at least 100 ms")
        return self

    @model_validator(mode="after")
    def _tts_voice_required(self):
        if self.tts.provider == "sarvam" and not self.tts.voice.strip():
            raise ValueError("A voice is required when the Indic voice is selected")
        return self


VoiceAccess = Literal["both", "aura", "cartesia"]
CreditPriority = Literal["credits_first", "voice_agent_first"]
CARTESIA_CREDIT_SWITCH_THRESHOLD = 500


class VoiceCredentials(BaseModel):
    organization_id: str
    tts_engine: Literal["aura", "cartesia"] = "aura"
    voice_access: VoiceAccess = "both"
    credential_mode: Literal["platform", "own"] = "own"
    engine: KeySlot = Field(default_factory=KeySlot)
    tts: KeySlot = Field(default_factory=KeySlot)
    allow_org_edit: bool = False
    llm: LlmSlot = Field(default_factory=LlmSlot)
    # Voice plan of the organization: "managed" = Standard, "custom" = Economy. Single source of truth.
    voice_engine: Literal["managed", "custom"] = "managed"
    custom_pipeline_enabled: bool = False  # legacy input only: read when voice_engine is absent, then kept in sync
    credit_priority: CreditPriority = "credits_first"
    # Optional per-part provider choice (Economy pipeline only). None = today's behavior.
    stack: Optional[VoiceStack] = None
    indic: KeySlot = Field(default_factory=KeySlot)  # key for the Indic parts (stored encrypted)
    updated_by: Optional[str] = None
    updated_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_flag(cls, data):
        if isinstance(data, dict):
            if "voice_engine" not in data:
                data = {**data, "voice_engine": "custom" if data.get("custom_pipeline_enabled") else "managed"}
            if "voice_access" not in data:
                ve = data.get("voice_engine", "managed")
                legacy_tts = data.get("tts_engine")
                # Legacy Economy orgs were locked to their single tts_engine; Standard orgs support both.
                inferred_access = legacy_tts if (ve == "custom" and legacy_tts in ("aura", "cartesia")) else "both"
                data = {**data, "voice_access": inferred_access}
        return data

    @model_validator(mode="after")
    def _indic_needs_economy(self):
        if self.stack is not None and self.stack.uses_indic and self.voice_engine != "custom":
            raise ValueError("The Indic voice stack requires the Economy voice plan")
        return self

    @model_validator(mode="after")
    def _sync_legacy_flag(self):
        self.custom_pipeline_enabled = self.voice_engine == "custom"
        if self.voice_access in ("aura", "cartesia"):
            self.tts_engine = self.voice_access
        return self


class ResolvedVoiceProfile(BaseModel):
    tts_engine: str
    voice_access: VoiceAccess = "both"
    engine_key: str
    tts_key: Optional[str] = None
    source: Literal["own", "platform"]
    billed_to: Literal["org_own_key", "platform"]
    custom_pipeline_allowed: bool = False
    voice_engine: Literal["managed", "custom"] = "managed"
    credit_priority: CreditPriority = "credits_first"
    tts_credits_remaining: Optional[int] = None
    # False while the Cartesia voice agent's own balance is known to be empty (so it cannot take calls)
    cartesia_agent_usable: bool = True
    # The organization's own language model settings, decrypted in memory only. Never log or return them.
    llm_endpoint: Optional[str] = None
    llm_api_key: Optional[str] = Field(None, repr=False)
    llm_deployment: Optional[str] = None
    llm_api_version: Optional[str] = None
    # Per-part provider choice and its key (decrypted in memory only). None = today's behavior.
    stack: Optional[VoiceStack] = None
    indic_key: Optional[str] = Field(None, repr=False)

    @property
    def indic_active(self) -> bool:
        """True only when a part really runs on the Indic provider; otherwise every code path is the legacy one."""
        return self.stack is not None and self.stack.uses_indic

    @property
    def needs_default_engine_key(self) -> bool:
        """The platform's own engine key is needed unless speech-to-text AND voice both run on the Indic provider."""
        if not self.indic_active:
            return True
        return self.stack.stt.provider != "sarvam" or self.stack.tts.provider != "sarvam"

    @property
    def has_voice_engine(self) -> bool:
        """A call can be placed: the engine key exists, or the stack makes the engine key unnecessary."""
        return bool(self.engine_key) or not self.needs_default_engine_key


class VoiceCredentialsMissing(Exception):
    """Raised when an organization has no usable voice credentials configured."""

    def __init__(self, message: str = "Voice credentials are not configured for this organization"):
        super().__init__(message)
