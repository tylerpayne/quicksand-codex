"""Request benchmark records."""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Sample(BaseModel):
    """A single guest's launch and dispatch times, in milliseconds."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    trial: int = Field(gt=0)
    mode: Literal["offline", "live", "offline-desktop", "live-desktop"]
    model: str
    boot_id: UUID
    vm_ready_ms: float = Field(gt=0)
    first_request_ms: float = Field(gt=0)
    cli_first_request_ms: float = Field(gt=0)
    request_sent_ms: float | None
    requests: int = Field(ge=1, le=3)
    tool_calls: int = Field(ge=0, le=2)

    @model_validator(mode="after")
    def validate_trial(self) -> Self:
        """Reject invalid timing order, missing requests and inconsistent modes."""
        if not self.vm_ready_ms <= self.first_request_ms <= self.cli_first_request_ms:
            raise ValueError("Invalid startup/dispatch time order")
        maximum = 2 if self.mode.endswith("-desktop") else 1
        if self.tool_calls > maximum:
            raise ValueError("Too many benchmark tool calls")
        if self.mode.startswith("offline") and (
            self.request_sent_ms is not None or self.tool_calls != maximum
        ):
            raise ValueError("Invalid local tool exchange")
        if self.mode.startswith("live") and (
            self.request_sent_ms is None or self.request_sent_ms < self.first_request_ms
        ):
            raise ValueError("Missing or invalid HTTP body write")
        if self.requests != 1 + self.tool_calls:
            raise ValueError("Unexpected number of requests")
        return self
