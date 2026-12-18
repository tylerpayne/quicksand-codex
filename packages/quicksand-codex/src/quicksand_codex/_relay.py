"""Forward only the guest's Responses requests to a fixed HTTPS destination."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from time import monotonic_ns
from uuid import UUID

import httpx
from pydantic import ValidationError

from ._types import (
    Envelope,
    ErrorEnvelope,
    Launch,
    Request,
    Response,
    Runtime,
    ToolOutput,
)

LOG = logging.getLogger(__name__)
ENDPOINT = "https://api.openai.com/v1/responses"


def _fixture(request: httpx.Request) -> httpx.Response:
    """Exercise the same two-turn exchange locally, including the guest tool."""
    body = Request.model_validate_json(request.content)
    if body.tool_choice == "auto":
        return httpx.Response(
            200,
            content=b'{"status":"completed","output":[{"type":"function_call","name":"get_runtime","arguments":"{}","call_id":"local"}]}',
        )
    # Echo the guest's actual runtime data so the dry run can verify its tool.
    item = ToolOutput.model_validate(body.input[-1])
    if item.call_id != "local":
        raise RuntimeError("Missing guest tool output")
    return httpx.Response(
        200,
        json={
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": item.output}],
                }
            ],
        },
    )


class Relay:
    """Bridge asynchronous Quicksand stdin/stdout without exposing an API key."""

    def __init__(self, launch: Launch, *, dry_run: bool, started_ns: int) -> None:
        """Validate credentials before attempting to boot."""
        self.launch = launch
        self._started_ns = started_ns
        self.dry_run = dry_run
        self._key = "offline" if dry_run else os.environ.get("OPENAI_API_KEY")
        if not self._key:
            raise RuntimeError("Set OPENAI_API_KEY or use --dry-run")
        self.reader = asyncio.StreamReader(limit=256 * 1024)
        self.boot_id: UUID | None = None
        self.requests = 0
        self.first_request_ns: int | None = None
        self.sent_ns: int | None = None

    def receive(self, chunk: str) -> None:
        """Collect partial or combined stdout frames from the guest."""
        self.reader.feed_data(chunk.encode())

    async def _dispatch(self, request: httpx.Request) -> None:
        """Record the first fully built request immediately before transport."""
        if self.first_request_ns is None:
            self.first_request_ns = monotonic_ns()
        self.requests += 1
        LOG.debug("Dispatching request %d, dry_run=%s", self.requests, self.dry_run)

    async def _trace(self, event: str, info: object) -> None:
        """Record when the first live HTTP body has been written."""
        if self.requests == 1 and event == "http11.send_request_body.complete":
            self.sent_ns = monotonic_ns()

    def _failure(self, response: httpx.Response) -> RuntimeError:
        """Retain the first dispatch timing even when the API rejects a request."""
        details = [f"Responses API returned HTTP {response.status_code}"]
        try:
            error = ErrorEnvelope.model_validate_json(response.content).error
        except ValidationError:
            # A proxy may return HTML. Keep the status and omit the response body.
            LOG.debug("No structured API error body")
        else:
            for code in (error.code, error.type):
                if code in {
                    "insufficient_quota",
                    "rate_limit_exceeded",
                    "model_not_found",
                    "invalid_api_key",
                    "invalid_request_error",
                    "billing_hard_limit_reached",
                    "unsupported_value",
                }:
                    details.append(code)
                    break
        if self.first_request_ns is not None:
            details.append(
                f"dispatch {(self.first_request_ns - self._started_ns) / 1e6:.2f} ms"
            )
        if self.sent_ns is not None:
            details.append(
                f"body written {(self.sent_ns - self._started_ns) / 1e6:.2f} ms"
            )
        return RuntimeError(" | ".join(details))

    def _validate(self, envelope: Envelope, previous: Response | None) -> None:
        """Keep the launch configuration and the two-request budget fixed."""
        if envelope.body.model != self.launch.model:
            raise RuntimeError("Guest attempted to change model")
        if self.boot_id is None:
            self.boot_id = envelope.boot_id
        if self.boot_id != envelope.boot_id:
            raise RuntimeError("Boot ID changed between requests")
        expected = "none" if self.requests else "auto"
        if envelope.body.tool_choice != expected:
            raise RuntimeError("Invalid tool selection")
        history = envelope.body.input
        if history[0] != {"role": "user", "content": self.launch.prompt}:
            raise RuntimeError("Guest did not submit the original prompt")
        if previous is None:
            if len(history) != 1:
                raise RuntimeError("Unexpected input on the first turn")
            return
        if history[1:-1] != [
            item.model_dump(exclude_unset=True) for item in previous.output
        ]:
            raise RuntimeError("Guest changed the response history")
        tool = ToolOutput.model_validate(history[-1])
        calls = [item for item in previous.output if item.type == "function_call"]
        if (
            len(calls) != 1
            or calls[0].name != "get_runtime"
            or calls[0].call_id != tool.call_id
        ):
            raise RuntimeError("Unexpected guest tool result")
        Runtime.model_validate_json(tool.output)

    async def stdin(self) -> AsyncIterator[bytes]:
        """Feed the prompt and model output back to the guest."""
        yield self.launch.model_dump_json().encode() + b"\n"
        transport = httpx.MockTransport(_fixture) if self.dry_run else None
        reply: Response | None = None
        async with httpx.AsyncClient(
            transport=transport,
            timeout=20,
            trust_env=False,
            follow_redirects=False,
            event_hooks={"request": [self._dispatch]},
        ) as client:
            for _ in range(2):
                line = await self.reader.readline()
                try:
                    envelope = Envelope.model_validate_json(line)
                    self._validate(envelope, reply)
                    response = await client.post(
                        ENDPOINT,
                        content=envelope.body.model_dump_json().encode(),
                        headers={
                            "Authorization": f"Bearer {self._key}",
                            "Content-Type": "application/json",
                        },
                        extensions={"trace": self._trace},
                    )
                    if response.status_code != 200:
                        raise self._failure(response)
                    reply = Response.model_validate_json(response.content)
                except ValidationError as error:
                    raise RuntimeError("Invalid guest or API response frame") from error
                if reply.status != "completed":
                    raise RuntimeError(f"Responses API returned status {reply.status}")
                yield (
                    reply.model_dump_json(
                        include={"output"}, exclude_unset=True
                    ).encode()
                    + b"\n"
                )
                if not any(item.type == "function_call" for item in reply.output):
                    return
