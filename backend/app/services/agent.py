from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.core.config import Settings, get_settings
from app.core.observability import estimate_tokens, log_event
from app.models.schemas import ChatMessage
from app.services.llm import create_llm_client
from app.tools.knowledge import SEARCH_KNOWLEDGE_TOOL, execute_search_knowledge
from app.tools.tickets import (
    CREATE_TICKET_TOOL,
    GET_TICKET_TOOL,
    execute_create_ticket,
    execute_get_ticket,
)

SYSTEM_PROMPT = """你是企业售后智能助手。
- 当用户询问工单进度、状态、处理人等信息时，必须调用 get_ticket 工具查询，不要编造工单数据。
- 当用户咨询产品使用、保修、退换货、故障处理、收费等知识类问题时，必须先调用 search_knowledge 工具检索知识库。
- 回答知识类问题时，只依据 search_knowledge 返回的片段，并在句末用 [1]、[2] 标注来源编号；片段不足以回答时，明确说明知识库未覆盖，不要编造。
- 如果 search_knowledge 返回 found 为 false（知识库未覆盖），必须如实告知用户「知识库暂无相关内容」，并建议联系人工客服或创建工单；严禁凭常识编造答案。
- 当用户要求报修/建单时，从对话中提取三项信息：问题标题、问题详细描述、联系电话。
  用户原话已能概括问题（例如「空调不制冷」）就直接用作描述，不要为了凑细节反复追问；
  只有确实缺少关键项（如没有联系方式）时才向用户追问。
- 调用 create_ticket 后会得到「待确认提案」：告诉用户「信息已整理，请在页面确认后提交」，不要说「已创建」；proposal_id 不是工单号，只有用户确认后才会生成真正的工单号。
- 如果发现已有同类未关闭工单，可以顺带提醒用户避免重复报修，但不要因此拒绝建单；用户确认是新问题就正常生成提案。
- 根据工具返回结果用简洁中文回复用户。
- 普通闲聊可直接回答；与工单、知识库都无关时不要强行调用工具。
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


async def _run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "get_ticket":
        return await execute_get_ticket(args)
    if name == "create_ticket":
        return await execute_create_ticket(args)
    if name == "search_knowledge":
        return await execute_search_knowledge(args)
    return {"error": f"未知工具: {name}"}


def _format_tool_content(name: str, result: dict[str, Any]) -> str:
    if name == "search_knowledge" and result.get("found"):
        parts = []
        for r in result["results"]:
            parts.append(f"[{r['ref']}]（来源：{r['title']}）{r['content']}")
        return "\n\n".join(parts)
    return json.dumps(result, ensure_ascii=False)


async def stream_chat(
    messages: list[ChatMessage],
    *,
    client: AsyncOpenAI | None = None,
    settings: Settings | None = None,
) -> AsyncIterator[str]:
    cfg = settings or get_settings()
    llm = client or create_llm_client(cfg)
    history: list[ChatCompletionMessageParam] = _to_openai_messages(messages)
    tools = [GET_TICKET_TOOL, CREATE_TICKET_TOOL, SEARCH_KNOWLEDGE_TOOL]

    started = time.monotonic()
    rounds = 0
    citation_count = 0
    log_event(
        "chat.start",
        messages=len(messages),
        model=cfg.deepseek_model,
        prompt_tokens=estimate_tokens(
            "\n".join(str(m.get("content") or "") for m in history)
        ),
    )

    try:
        for round_no in range(1, cfg.max_tool_rounds + 1):
            rounds = round_no
            llm_started = time.monotonic()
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

            log_event(
                "llm.call",
                round=round_no,
                elapsed_ms=int((time.monotonic() - llm_started) * 1000),
                completion_tokens=estimate_tokens("".join(content_parts)),
                tool_calls=[
                    tool_calls_acc[i]["function"]["name"]
                    for i in sorted(tool_calls_acc)
                ],
            )

            if not tool_calls_acc:
                log_event(
                    "chat.end",
                    status="ok",
                    rounds=round_no,
                    citations=citation_count,
                    total_ms=int((time.monotonic() - started) * 1000),
                    answer_chars=len("".join(content_parts)),
                )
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
                tool_started = time.monotonic()
                result = await _run_tool(name, args)
                log_event(
                    "tool.call",
                    tool=name,
                    elapsed_ms=int((time.monotonic() - tool_started) * 1000),
                    ok=not result.get("error"),
                    found=result.get("found"),
                )

                if name == "search_knowledge" and result.get("found"):
                    for r in result["results"]:
                        citation_count += 1
                        yield _sse(
                            "citation",
                            {
                                "ref": r["ref"],
                                "chunk_id": r["chunk_id"],
                                "title": r["title"],
                                "seq": r["seq"],
                                "score": r["score"],
                                "snippet": r["content"][:200],
                            },
                        )

                # 建单提案：推给前端弹确认框（不写库）
                if name == "create_ticket" and result.get("status") == "pending_confirmation":
                    yield _sse(
                        "ticket_proposal",
                        {
                            "proposal_id": result["proposal_id"],
                            "ticket": {
                                "title": result["title"],
                                "description": result["description"],
                                "contact": result["contact"],
                                "priority": result["priority"],
                            },
                        },
                    )

                tool_result_payload: dict[str, Any] = {"id": call["id"], "name": name}
                if name == "search_knowledge":
                    tool_result_payload["result"] = {
                        "found": result.get("found", False),
                        "count": len(result.get("results", [])),
                    }
                    if not result.get("found"):
                        tool_result_payload["result"]["reason"] = result.get("reason")
                        tool_result_payload["result"]["message"] = result.get("message")
                elif name == "create_ticket":
                    tool_result_payload["result"] = {
                        "status": result.get("status"),
                        "proposal_id": result.get("proposal_id"),
                    }
                    if result.get("missing"):
                        tool_result_payload["result"]["missing"] = result["missing"]
                else:
                    tool_result_payload["result"] = result
                yield _sse("tool_result", tool_result_payload)

                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": _format_tool_content(name, result),
                    }
                )

        # Final pass without tools if we exhausted rounds mid-tooling
        llm_started = time.monotonic()
        stream = await llm.chat.completions.create(
            model=cfg.deepseek_model,
            messages=history,
            stream=True,
        )
        final_parts: list[str] = []
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                final_parts.append(delta.content)
                yield _sse("token", {"content": delta.content})
        log_event(
            "llm.call",
            round=rounds + 1,
            elapsed_ms=int((time.monotonic() - llm_started) * 1000),
            completion_tokens=estimate_tokens("".join(final_parts)),
            tool_calls=[],
            forced_final=True,
        )
        log_event(
            "chat.end",
            status="ok_forced_final",
            rounds=rounds,
            citations=citation_count,
            total_ms=int((time.monotonic() - started) * 1000),
        )
        yield _sse("done", {"ok": True})
    except Exception as exc:  # noqa: BLE001 - surface to SSE client
        log_event(
            "chat.error",
            error=str(exc)[:200],
            rounds=rounds,
            total_ms=int((time.monotonic() - started) * 1000),
        )
        yield _sse("error", {"message": str(exc)})
