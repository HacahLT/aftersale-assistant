"""最小 MCP 客户端：验证 MCP Server 能被外部客户端发现工具并调用。

用法：
    cd backend
    python scripts/mcp_client_demo.py

流程：以子进程方式拉起 mcp_server.py → initialize → list_tools → call_tool。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
SERVER = ROOT / "scripts" / "mcp_server.py"

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("=== 工具列表 ===")
            for t in tools.tools:
                first_line = (t.description or "").split("\n")[0]
                print(f"- {t.name}: {first_line}")

            print("\n=== 调用 get_ticket(T-1001) ===")
            result = await session.call_tool("get_ticket", {"ticket_id": "T-1001"})
            for item in result.content:
                text = getattr(item, "text", None)
                if text is not None:
                    print(text)

            print("\n=== 调用 search_knowledge(空调保修多久) ===")
            result = await session.call_tool("search_knowledge", {"query": "空调保修多久"})
            for item in result.content:
                text = getattr(item, "text", None)
                if text is not None:
                    print(text[:300] + ("…" if len(text) > 300 else ""))


if __name__ == "__main__":
    asyncio.run(main())
