"""Scripted Responses wire exchanges for offline demos and benchmarks."""

import json
from uuid import uuid4

import httpx
from pydantic import JsonValue

from ._types import CommandOutput, Execute, FixtureItem, FixtureRequest, Runtime


def _answer(item: FixtureItem) -> str:
    """Validate real guest output before echoing it as an offline answer."""
    if item.type != "function_call_output" or not isinstance(item.output, str):
        raise RuntimeError("Missing function result in offline exchange")
    if item.call_id == "runtime":
        return Runtime.model_validate_json(item.output).model_dump_json()
    if item.call_id == "read":
        result = CommandOutput.model_validate_json(item.output)
        if result.exit_code == 0 and result.stdout.strip() == "Hello from the desktop":
            return result.stdout.strip()
    raise RuntimeError("Offline fixture could not verify the guest tool output")


def _output(request: FixtureRequest) -> list[JsonValue]:
    """Play a runtime probe or type in the guest terminal and read the file."""
    last = request.input[-1]
    if last.role == "user":
        if any(tool.type == "computer" for tool in request.tools):
            return [
                {
                    "type": "computer_call",
                    "id": "cu_demo",
                    "call_id": "desktop",
                    "status": "completed",
                    "pending_safety_checks": [],
                    "actions": [
                        {"type": "click", "button": "left", "x": 300, "y": 200},
                        {
                            "type": "type",
                            "text": "echo 'Hello from the desktop' | tee /tmp/quicksand-demo",
                        },
                        {"type": "keypress", "keys": ["ENTER"]},
                        {"type": "wait"},
                        {"type": "screenshot"},
                    ],
                }
            ]
        return [
            {
                "type": "function_call",
                "id": "fc_runtime",
                "call_id": "runtime",
                "name": "get_runtime",
                "arguments": "{}",
                "status": "completed",
            }
        ]
    if last.type == "computer_call_output" and last.call_id == "desktop":
        return [
            {
                "type": "function_call",
                "id": "fc_read",
                "call_id": "read",
                "name": "execute",
                "status": "completed",
                "arguments": Execute(
                    command="cat /tmp/quicksand-demo", cwd=None
                ).model_dump_json(),
            }
        ]
    return [
        {
            "type": "message",
            "id": "msg_demo",
            "role": "assistant",
            "status": "completed",
            "content": [
                {"type": "output_text", "text": _answer(last), "annotations": []}
            ],
        }
    ]


def offline_response(request: httpx.Request) -> httpx.Response:
    """Exercise the real SDK serializer, event decoder and tool loop, without a socket."""
    body = FixtureRequest.model_validate_json(request.content)
    if request.url.path == "/v1/responses/compact":
        return httpx.Response(
            200,
            json={
                "object": "response.compaction",
                "id": "cmp_demo",
                "created_at": 0,
                "output": [
                    {
                        "id": "cmp_fixture",
                        "type": "compaction",
                        "encrypted_content": "offline",
                    }
                ],
            },
        )
    if request.url.path != "/v1/responses":
        raise RuntimeError("Unexpected offline API path")
    response = {
        "id": f"resp_{uuid4().hex}",
        "object": "response",
        "created_at": 0,
        "model": body.model,
        "status": "completed",
        "output": _output(body),
    }
    if not body.stream:
        return httpx.Response(200, json=response)
    events = []
    if body.input[-1].type == "function_call_output":
        events.append(
            {"type": "response.output_text.delta", "delta": _answer(body.input[-1])}
        )
    events.append({"type": "response.completed", "response": response})
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
    )
