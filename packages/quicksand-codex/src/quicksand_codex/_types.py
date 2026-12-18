"""Typed wire formats for the guest, the HTTP relay and the CLI."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class _Frame(BaseModel):
    """Reject unrecognized fields from the guest."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Launch(_Frame):
    """Data that may enter the VM."""

    prompt: str = Field(min_length=1, max_length=16384)
    model: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,100}$")


class Reasoning(_Frame):
    """The benchmark requests no reasoning budget."""

    effort: Literal["none"]


class Function(_Frame):
    """Allow one custom, read-only function and no hosted tools."""

    type: Literal["function"]
    name: Literal["get_runtime"]
    description: str
    parameters: JsonValue
    strict: Literal[True]


class Request(_Frame):
    """The guest's bounded Responses API request."""

    model: str
    input: list[JsonValue] = Field(min_length=1, max_length=16)
    store: Literal[False]
    reasoning: Reasoning
    parallel_tool_calls: Literal[False]
    max_output_tokens: Literal[256]
    tools: tuple[Function]
    tool_choice: Literal["auto", "none"]


class Envelope(_Frame):
    """Route only the request body to OpenAI."""

    boot_id: UUID
    body: Request


class ToolOutput(_Frame):
    """The only result the VM can append to a tool exchange."""

    type: Literal["function_call_output"]
    call_id: str
    output: str = Field(max_length=1024)


class Runtime(_Frame):
    """Runtime facts returned by get_runtime."""

    os: Literal["linux"]
    kernel: str
    arch: str
    node: str


class OutputItem(BaseModel):
    """Preserve the full item for stateless follow-up requests."""

    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)
    type: str
    call_id: str | None = None
    name: str | None = None


class Response(BaseModel):
    """Only pass model output items back to the guest."""

    model_config = ConfigDict(hide_input_in_errors=True)
    status: str
    output: list[OutputItem]


class ApiError(BaseModel):
    """Read only a stable error classification, never raw error messages."""

    code: str | None = None
    type: str | None = None


class ErrorEnvelope(BaseModel):
    """An unsuccessful Responses API exchange."""

    error: ApiError


class Answer(_Frame):
    """The guest's terminal message."""

    text: str = Field(min_length=1)
    tool_calls: Literal[0, 1]


class AgentResult(Answer):
    """One fresh VM run with host monotonic timestamps in nanoseconds."""

    boot_id: UUID
    model: str
    dry_run: bool
    started_ns: int
    vm_ready_ns: int
    first_request_ns: int
    request_sent_ns: int | None
    requests: Literal[1, 2]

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
