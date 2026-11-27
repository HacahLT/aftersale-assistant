"""把 3 个业务工具封装成 MCP Server（stdio 传输）。

外部 MCP 客户端（MCP Inspector / Claude Desktop / 自带 client）通过 stdio 连接后，
可以 `list_tools` 看到三个工具并调用，实现「工具复用」——同一套能力既供本项目
Agent 使用，也能被外部客户端调用。

启动（通常由客户端拉起，不必手动运行）：
    python scripts/mcp_server.py

注意：get_ticket / search_knowledge 依赖数据库，运行前需保证 SSH 隧道已开。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from app.tools.knowledge import execute_search_knowledge  # noqa: E402
from app.tools.tickets import execute_create_ticket, execute_get_ticket  # noqa: E402

mcp = FastMCP("aftersale-assistant")


@mcp.tool()
async def get_ticket(ticket_id: str) -> str:
    """根据工单号查询售后工单详情（状态、处理人、联系方式、优先级）。

    Args:
        ticket_id: 工单号，例如 T-1001
    """
    return json.dumps(await execute_get_ticket({"ticket_id": ticket_id}), ensure_ascii=False)


@mcp.tool()
async def search_knowledge(query: str) -> str:
    """在售后知识库中检索与问题相关的片段（混合检索 + 拒答判定）。

    Args:
        query: 检索查询，例如「空调保修多久」
    """
    return json.dumps(await execute_search_knowledge({"query": query}), ensure_ascii=False)


@mcp.tool()
async def create_ticket(
    title: str,
    description: str,
    contact: str,
    priority: str = "medium",
) -> str:
    """创建售后工单（只生成待确认提案，不直接写库）。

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


if __name__ == "__main__":
    mcp.run()
