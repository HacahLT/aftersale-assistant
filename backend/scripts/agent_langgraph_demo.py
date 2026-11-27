"""LangGraph 对照版：与手写版（agent.py）功能相同，用于对比封装差异。

对照点：
1. **工具封装**：手写版是三份 JSON schema dict + 手动 if/elif 分发；
   这里用 @tool 装饰器，schema 从函数签名与 docstring 自动生成。
2. **循环控制**：手写版是 `for _ in range(max_tool_rounds)` + 手动把 tool_calls
   拼回 messages；这里是 StateGraph 的 agent→tools→agent 循环 + 条件边，
   轮次由 recursion_limit 兜底。
3. **状态管理**：手写版是函数内的 messages 列表；这里是 TypedDict state +
   add_messages reducer，节点只返回增量。

注意：本对照版是命令行 demo（不接 SSE），前端仍走手写版 agent。

用法：
    cd backend
    python scripts/agent_langgraph_demo.py "查一下工单 T-1001"
    python scripts/agent_langgraph_demo.py "空调保修多久"
    python scripts/agent_langgraph_demo.py "空调不制冷，帮我报修，电话 13800001111"
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, Any, TypedDict

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from langchain_openai import ChatOpenAI  # noqa: E402
from langgraph.graph import END, StateGraph  # noqa: E402
from langgraph.graph.message import add_messages  # noqa: E402
from langgraph.prebuilt import ToolNode, tools_condition  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.pool import close_pool  # noqa: E402
from app.services.agent import SYSTEM_PROMPT  # noqa: E402
from app.tools.knowledge import execute_search_knowledge  # noqa: E402
from app.tools.tickets import execute_create_ticket, execute_get_ticket  # noqa: E402


# ---------------- 工具：[tool] 装饰器，schema 自动生成 ----------------
# 对比手写版：那边要手写 "type": "function" / parameters / required 整段 JSON。


@tool
async def get_ticket(ticket_id: str) -> str:
    """根据工单号查询售后工单详情（状态、处理人、联系方式、优先级）。用户询问工单进度、处理情况时调用。

    Args:
        ticket_id: 工单号，例如 T-1001
    """
    return json.dumps(await execute_get_ticket({"ticket_id": ticket_id}), ensure_ascii=False)


@tool
async def search_knowledge(query: str) -> str:
    """在售后知识库中检索与用户问题相关的片段。用户咨询产品使用、保修、退换货、故障处理、收费等知识类问题时调用。

    Args:
        query: 检索查询，例如「空调保修多久」
    """
    return json.dumps(await execute_search_knowledge({"query": query}), ensure_ascii=False)


@tool
async def create_ticket(
    title: str,
    description: str,
    contact: str,
    priority: str = "medium",
) -> str:
    """创建售后工单（只生成待确认提案，不写库）。调用前需已收集问题标题、详细描述、联系电话。

    Args:
        title: 问题标题，例如「空调不制冷」
        description: 问题详细描述
        contact: 用户联系电话
        priority: 优先级，low/medium/high，默认 medium
    """
    return json.dumps(
        await execute_create_ticket(
            {
                "title": title,
                "description": description,
                "contact": contact,
                "priority": priority,
            }
        ),
        ensure_ascii=False,
    )


TOOLS = [get_ticket, search_knowledge, create_ticket]


# ---------------- 图：状态 + 两个节点 + 条件边 ----------------


class GraphState(TypedDict):
    messages: Annotated[list, add_messages]


def build_graph():
    """构建 agent → tools → agent 的循环图。

    对比手写版：那边是 `for _ in range(max_tool_rounds)` 里手动解析
    tool_calls 增量、执行、再 append 回 messages；这里每个节点只返回增量。
    """
    cfg = get_settings()
    llm = ChatOpenAI(
        model=cfg.deepseek_model,
        api_key=cfg.deepseek_api_key,
        base_url=cfg.deepseek_base_url,
        temperature=0,
    ).bind_tools(TOOLS)

    async def agent_node(state: GraphState) -> dict[str, Any]:
        response = await llm.ainvoke(state["messages"])
        return {"messages": [response]}

    graph = StateGraph(GraphState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(TOOLS))
    graph.set_entry_point("agent")
    # 有 tool_calls → 去 tools 节点；没有 → 结束
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", "__end__": END})
    graph.add_edge("tools", "agent")
    return graph.compile()


async def run(question: str) -> None:
    app = build_graph()
    # recursion_limit 是 LangGraph 的死循环兜底，对应手写版的 max_tool_rounds
    result = await app.ainvoke(
        {"messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=question)]},
        config={"recursion_limit": 8},
    )

    print(f"\n问题：{question}")
    print("=" * 60)
    for msg in result["messages"]:
        kind = type(msg).__name__
        if kind == "HumanMessage":
            continue
        if kind == "SystemMessage":
            continue
        if kind == "AIMessage":
            calls = getattr(msg, "tool_calls", None) or []
            if calls:
                for call in calls:
                    print(f"[工具调用] {call['name']}({json.dumps(call['args'], ensure_ascii=False)})")
            if msg.content:
                print(f"[回答] {msg.content}")
        elif kind == "ToolMessage":
            text = str(msg.content)
            print(f"[工具结果] {text[:300]}{'…' if len(text) > 300 else ''}")
    print("=" * 60)


async def main() -> None:
    if len(sys.argv) < 2:
        question = "空调保修多久"
    else:
        question = " ".join(sys.argv[1:])
    try:
        await run(question)
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
