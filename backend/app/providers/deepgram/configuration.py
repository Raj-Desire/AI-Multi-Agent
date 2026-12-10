"""
Deepgram Voice Agent API Configuration Schemas
Follows Deepgram Voice Agent SettingsConfiguration specification (Agent V1 API).
"""

from typing import Union, Optional, Dict, Any, List
from pydantic import BaseModel, Field, PrivateAttr


class DeepgramAudioInput(BaseModel):
    encoding: str = "mulaw"
    sample_rate: int = 8000


class DeepgramAudioOutput(BaseModel):
    encoding: str = "mulaw"
    sample_rate: int = 8000
    container: str = "none"


class DeepgramAudioConfig(BaseModel):
    input: DeepgramAudioInput = Field(default_factory=DeepgramAudioInput)
    output: DeepgramAudioOutput = Field(default_factory=DeepgramAudioOutput)


class DeepgramListenProvider(BaseModel):
    type: str = "deepgram"
    model: str = "nova-3"
    language: Optional[str] = "en"
    smart_format: Optional[bool] = True
    keyterms: Optional[List[str]] = None
    endpointing: Optional[int] = 450  # 450ms balanced turn-taking endpointing buffer for rapid continuous speech
    # Flux speech models detect the end of a turn themselves (no endpointing) and can start the reply early.
    version: Optional[str] = None
    eot_threshold: Optional[float] = None
    eager_eot_threshold: Optional[float] = None
    eot_timeout_ms: Optional[int] = None
    language_hints: Optional[List[str]] = None  # flux-general-multi only


class DeepgramListenConfig(BaseModel):
    provider: DeepgramListenProvider = Field(default_factory=DeepgramListenProvider)


class DeepgramThinkProvider(BaseModel):
    type: str = "open_ai"
    model: str = "gpt-4o-mini"
    temperature: float = 0.7


class DeepgramThinkEndpoint(BaseModel):
    url: str
    headers: Dict[str, str] = Field(default_factory=dict)


class DeepgramThinkConfig(BaseModel):
    provider: DeepgramThinkProvider = Field(default_factory=DeepgramThinkProvider)
    endpoint: Optional[DeepgramThinkEndpoint] = None
    prompt: str
    functions: List[Dict[str, Any]] = Field(default_factory=list)


class DeepgramSpeakProvider(BaseModel):
    type: str = "deepgram"  # "deepgram" | "cartesia"
    version: Optional[str] = "v2"
    model: Optional[str] = "flux-hannah-en"
    model_id: Optional[str] = None
    voice: Optional[Dict[str, Any]] = None
    language: Optional[str] = None  # Cartesia only: language the voice is told it is speaking
    speed: Optional[Union[float, str]] = 1.0  # a number, or for Sonic: slowest/slow/normal/fast/fastest


class DeepgramSpeakEndpoint(BaseModel):
    """Bring-your-own speech vendor endpoint; sibling of provider. Header values are secrets."""
    url: str
    headers: Dict[str, str] = Field(default_factory=dict, repr=False)


class DeepgramSpeakConfig(BaseModel):
    provider: DeepgramSpeakProvider = Field(default_factory=DeepgramSpeakProvider)
    endpoint: Optional[DeepgramSpeakEndpoint] = None

    @property
    def model(self) -> str:
        if self.provider.type == "cartesia":
            voice_id = self.provider.voice.get("id", "") if isinstance(self.provider.voice, dict) else ""
            return f"sonic:{voice_id}"
        return self.provider.model or "flux-hannah-en"


class DeepgramAgentContext(BaseModel):
    """Conversation so far, so the model knows what was already said (e.g. a greeting played from pre-rendered audio)."""
    messages: List[Dict[str, Any]] = Field(default_factory=list)


class DeepgramAgentConfig(BaseModel):
    greeting: Optional[str] = None
    context: Optional[DeepgramAgentContext] = None
    listen: DeepgramListenConfig = Field(default_factory=DeepgramListenConfig)
    think: DeepgramThinkConfig
    speak: DeepgramSpeakConfig = Field(default_factory=DeepgramSpeakConfig)


class DeepgramSettingsConfiguration(BaseModel):
    """The root payload sent as Settings to Deepgram (wss://agent.deepgram.com/v1/agent/converse)."""
    type: str = "Settings"
    audio: DeepgramAudioConfig = Field(default_factory=DeepgramAudioConfig)
    agent: DeepgramAgentConfig

    # Server-side scope (organization + attached document ids) for the live knowledge search tool.
    # Private attribute: never serialized into the payload sent to the voice engine.
    _knowledge_scope: Optional[Dict[str, Any]] = PrivateAttr(default=None)

    @property
    def knowledge_scope(self) -> Optional[Dict[str, Any]]:
        return self._knowledge_scope

    @knowledge_scope.setter
    def knowledge_scope(self, value: Optional[Dict[str, Any]]) -> None:
        self._knowledge_scope = value


class DeepgramInjectAgentMessage(BaseModel):
    """Payload to force the agent to speak an exact text message or greeting."""
    type: str = "InjectAgentMessage"
    message: str
    behavior: str = "default"  # "default" | "queue" | "interrupt"


class DeepgramInjectUserMessage(BaseModel):
    """Payload to simulate a user speech turn by injecting text directly into the conversation."""
    type: str = "InjectUserMessage"
    content: str



class DeepgramUpdatePrompt(BaseModel):
    """Payload to update the agent's prompt mid-session."""
    type: str = "UpdatePrompt"
    prompt: str


class DeepgramKeepAlive(BaseModel):
    """Payload to keep long-running WebSocket sessions active."""
    type: str = "KeepAlive"
