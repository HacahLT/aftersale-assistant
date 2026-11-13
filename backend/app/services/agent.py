from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.core.config import Settings, get_settings
from app.models.schemas import ChatMessage
from app.services.llm import create_llm_client
from app.tools.tickets import execute_tool, tool_definitions

SYSTEM_PROMPT = """你是企业售后智能助手。
- 当用户询问工单进度、状态、处理人等信息时，必须调用 get_ticket 工具查询，不要编造工单数据。
- 根据工具返回结果用简洁中文回复用户。
- 普通咨询可直接回答；与工单无关时不要强行调用工具。
"""


def _sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def _to_openai_messages(messages: list[ChatMessage]) -> list[ChatCompletionMessageParam]:
    converted: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ]
    for msg in messages:
        converted.append({"role": msg.role, "content": msg.content})
    return converted


async def stream_chat(
    messages: list[ChatMessage],
    *,
    client: AsyncOpenAI | None = None,
    settings: Settings | None = None,
) -> AsyncIterator[str]:
    cfg = settings or get_settings()
    llm = client or create_llm_client(cfg)
    history: list[ChatCompletionMessageParam] = _to_openai_messages(messages)
    tools = tool_definitions()

    try:
        for _ in range(cfg.max_tool_rounds):
            stream = await llm.chat.completions.create(
                model=cfg.deepseek_model,
                messages=history,
                tools=tools,
                tool_choice="auto",
                stream=True,
            )

            role = "assistant"
            content_parts: list[str] = []
            tool_calls_acc: dict[int, dict[str, Any]] = {}

            async for chunk in stream:
                print("chunk", chunk)
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.role:
                    role = delta.role
                if delta.content:
                    content_parts.append(delta.content)
                    yield _sse("token", {"content": delta.content})
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        slot = tool_calls_acc.setdefault(
                            idx,
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if tc.id:
                            slot["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                slot["function"]["name"] = tc.function.name
                            if tc.function.arguments:
                                slot["function"]["arguments"] += tc.function.arguments

            if not tool_calls_acc:
                yield _sse("done", {"ok": True})
                return

            assistant_tool_msg: dict[str, Any] = {
                "role": role,
                "content": "".join(content_parts) or None,
                "tool_calls": [],
            }
            ordered_calls = [tool_calls_acc[i] for i in sorted(tool_calls_acc)]
            for call in ordered_calls:
                assistant_tool_msg["tool_calls"].append(
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["function"]["name"],
                            "arguments": call["function"]["arguments"],
                        },
                    }
                )
            history.append(assistant_tool_msg)  # type: ignore[arg-type]

            for call in ordered_calls:
                name = call["function"]["name"]
                raw_args = call["function"]["arguments"] or "{}"
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = {}
                yield _sse(
                    "tool_call",
                    {"id": call["id"], "name": name, "arguments": args},
                )
                result = execute_tool(name, args)
                yield _sse(
                    "tool_result",
                    {"id": call["id"], "name": name, "result": result},
                )
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        # Final pass without tools if we exhausted rounds mid-tooling
        stream = await llm.chat.completions.create(
            model=cfg.deepseek_model,
            messages=history,
            stream=True,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                yield _sse("token", {"content": delta.content})
        yield _sse("done", {"ok": True})
    except Exception as exc:  # noqa: BLE001 - surface to SSE client
        yield _sse("error", {"message": str(exc)})
