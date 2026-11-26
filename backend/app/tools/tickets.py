"""get_ticket 工具：查工单（第 4 周起读 PostgreSQL，不再读 mock JSON）。"""
from __future__ import annotations

from typing import Any

from app.db import tickets_repo

GET_TICKET_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "get_ticket",
        "description": (
            "根据工单号查询售后工单详情，包括状态、处理人、联系方式、优先级等。"
            "当用户询问工单进度、处理情况时调用此工具。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "ticket_id": {
                    "type": "string",
                    "description": "工单号，例如 T-1001",
                }
            },
            "required": ["ticket_id"],
        },
    },
}


async def execute_get_ticket(arguments: dict[str, Any]) -> dict[str, Any]:
    """执行 get_ticket：按工单号查库。"""
    ticket_id = str(arguments.get("ticket_id", "")).strip()
    if not ticket_id:
        return {"found": False, "ticket_id": "", "message": "ticket_id 不能为空"}

    ticket = await tickets_repo.get_ticket(ticket_id)
    if ticket is None:
        return {
            "found": False,
            "ticket_id": ticket_id,
            "message": f"未找到工单 {ticket_id}，请确认工单号是否正确。",
        }
    return {"found": True, "ticket": ticket}


def tool_definitions() -> list[dict[str, Any]]:
    return [GET_TICKET_TOOL]
