"""Encode and decode host-side Responses API exchanges."""

from collections.abc import Callable
from typing import cast

from openai import AsyncOpenAI, omit
from openai.types.responses import (
    CompactedResponse,
    Response,
    ResponseInputParam,
    ResponseOutputItem,
    ResponseStreamEvent,
    ResponseTextConfigParam,
)
from openai.types.responses.response_input_param import ResponseInputItemParam

from ._tools import tools
from ._types import AgentOptions, CompactionWindow


def replay(output: list[ResponseOutputItem]) -> ResponseInputParam:
    """Serialize SDK items for replay, preserving encrypted state and message phases."""
    # The SDK exposes distinct TypedDict input and model output types for the
    # same wire items. Preserve all fields the service actually returned.
    return [cast(ResponseInputItemParam, item.to_dict()) for item in output]


async def compact(
    client: AsyncOpenAI,
    history: ResponseInputParam,
    *,
    model: str,
    instructions: str,
) -> tuple[CompactedResponse, ResponseInputParam]:
    """Return a verified replacement window without mutating the current history."""
    raw = await client.responses.with_raw_response.compact(
        model=model,
        input=history,
        instructions=instructions,
    )
    result = raw.parse()
    # SDK 2.54 models compacted user inputs as assistant output. Decode
    # the actual wire window so input_text and any extra fields survive.
    window = CompactionWindow.model_validate_json(raw.content)
    if not any(
        item.type == "compaction" and item.encrypted_content for item in window.output
    ):
        raise RuntimeError("Compaction did not return a replacement window")
    # Standalone compaction returns a complete window, including any
    # retained user items. Unlike automatic compaction it must not be pruned.
    retained: ResponseInputParam = [
        cast(ResponseInputItemParam, item.model_dump(exclude_unset=True))
        for item in window.output
    ]
    return result, retained


async def request(
    client: AsyncOpenAI,
    history: ResponseInputParam,
    *,
    options: AgentOptions,
    instructions: str,
    desktop: bool,
    allow_tools: bool,
    on_text: Callable[[str], None] | None,
    on_event: Callable[[ResponseStreamEvent], None] | None,
    text: ResponseTextConfigParam | None,
) -> Response:
    """Consume a complete result, streaming text only when requested."""
    reply = await client.responses.create(
        model=options.model,
        instructions=instructions,
        input=history,
        store=False,
        include=["reasoning.encrypted_content"],
        reasoning={
            "effort": options.reasoning_effort,
            "summary": options.reasoning_summary,
        }
        if options.reasoning_summary
        else {"effort": options.reasoning_effort},
        prompt_cache_key=options.prompt_cache_key or omit,
        tools=tools(desktop=desktop, computer_tool=options.computer_tool),
        parallel_tool_calls=False,
        tool_choice="auto" if allow_tools else "none",
        max_output_tokens=options.max_output_tokens,
        context_management=[
            {"type": "compaction", "compact_threshold": options.compact_threshold}
        ]
        if options.compact_threshold is not None
        else omit,
        text=text if text is not None else omit,
        stream=on_text is not None or on_event is not None,
    )
    if isinstance(reply, Response):
        return reply
    async with reply:
        async for event in reply:
            if on_event is not None:
                on_event(event)
            if event.type == "response.output_text.delta" and on_text is not None:
                on_text(event.delta)
            elif (
                event.type == "response.completed"
                or event.type == "response.incomplete"
                or event.type == "response.failed"
            ):
                return event.response
            elif event.type == "error":
                raise RuntimeError("Responses stream reported an error")
    raise RuntimeError("Responses stream ended before completion")
