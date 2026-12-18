"""Public turn results and private tool contracts."""

from typing import Literal
from uuid import UUID

from openai.types.responses.computer_action import ComputerAction
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

DEFAULT_MODEL = "gpt-6-luna"
type ComputerToolMode = Literal["native", "function"]
type Summary = Literal["auto", "concise", "detailed"]
type Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]


class _Record(BaseModel):
    """Keep prompts and command output out of diagnostics."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class WindowItem(BaseModel):
    """Opaque item from the compact endpoint, including retained user inputs."""

    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)
    type: str | None = None
    encrypted_content: str | None = None


class CompactionWindow(BaseModel):
    """Preserve the canonical window independently of SDK output-only models."""

    model_config = ConfigDict(hide_input_in_errors=True)
    output: list[WindowItem]


class FixtureItem(BaseModel):
    """Fields the local endpoint needs from the last input item."""

    type: str | None = None
    role: str | None = None
    call_id: str | None = None
    output: JsonValue = None


class FixtureTool(BaseModel):
    """Tool selector for the scripted desktop demo."""

    type: str


class FixtureRequest(BaseModel):
    """Relevant parts of the SDK's serialized request."""

    model: str
    input: list[FixtureItem]
    tools: tuple[FixtureTool, ...] = ()
    stream: bool = False


class AgentOptions(_Record):
    """Host-owned settings stay fixed across all turns on one agent."""

    model: str = Field(
        default=DEFAULT_MODEL,
        max_length=128,
        pattern=r"^(?:[a-zA-Z0-9_-]+/)?[a-zA-Z0-9._:-]+$",
    )
    instructions: str = ""
    computer_tool: ComputerToolMode = "native"
    reasoning_effort: Effort = "none"
    reasoning_summary: Summary | None = None
    prompt_cache_key: str | None = Field(default=None, min_length=1, max_length=64)
    compact_threshold: int | None = Field(default=100_000, gt=0)
    max_tool_calls: int = Field(default=12, ge=0, le=100)
    max_output_tokens: int = Field(default=4096, ge=16)
    timeout: float = Field(default=180, gt=0, allow_inf_nan=False)


class DesktopActions(_Record):
    """Batch of guest actions for Responses gateways with function tools."""

    actions: list[ComputerAction] = Field(min_length=1, max_length=32)


class GetRuntime(_Record):
    """The runtime probe takes no arguments."""


class Execute(_Record):
    """Run a Bash command in the VM. Use a null cwd for the default directory."""

    command: str = Field(min_length=1, max_length=32_768)
    cwd: str | None = Field(max_length=4096)

    @field_validator("command", "cwd")
    @classmethod
    def validate_argument(cls, value: str | None) -> str | None:
        """Reject strings that cannot be passed to a Linux process."""
        if value is not None and ("\x00" in value or not value.strip()):
            raise ValueError("Expected nonempty text without NUL")
        return value


class CommandOutput(_Record):
    """Bounded execution results returned to the model."""

    exit_code: int
    stdout: str
    stderr: str
    truncated: bool


class Runtime(_Record):
    """Runtime facts read from a Linux guest."""

    os: Literal["linux"]
    kernel: str
    arch: str
    node: str


class AgentTurn(_Record):
    """Answer and counts across all model requests in one user turn."""

    text: str = Field(min_length=1)
    requests: int = Field(ge=1)
    tool_calls: int = Field(ge=0)
    response_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    compactions: int = 0


class AgentResult(AgentTurn):
    """A fresh launch measured with the host's monotonic clock."""

    boot_id: UUID
    model: str
    dry_run: bool
    started_ns: int
    vm_ready_ns: int
    first_request_ns: int
    request_sent_ns: int | None

    @property
    def first_request_ms(self) -> float:
        """Return elapsed milliseconds from launch to HTTP dispatch."""
        return (self.first_request_ns - self.started_ns) / 1e6

    @property
    def vm_ready_ms(self) -> float:
        """Return elapsed milliseconds from launch to VM readiness."""
        return (self.vm_ready_ns - self.started_ns) / 1e6

    @property
    def request_sent_ms(self) -> float | None:
        """Return time through the first live HTTP body write when available."""
        if self.request_sent_ns is None:
            return None
        return (self.request_sent_ns - self.started_ns) / 1e6
