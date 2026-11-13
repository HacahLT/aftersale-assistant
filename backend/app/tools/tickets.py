from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings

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


@lru_cache
def _load_tickets() -> dict[str, dict[str, Any]]:
    path: Path = get_settings().tickets_path
    with path.open(encoding="utf-8") as f:
        items = json.load(f)
    return {item["id"].upper(): item for item in items}


def get_ticket(ticket_id: str) -> dict[str, Any]:
    """Lookup a ticket by id from the mock JSON store."""
    key = ticket_id.strip().upper()
    tickets = _load_tickets()
    ticket = tickets.get(key)
    if ticket is None:
        return {
            "found": False,
            "ticket_id": ticket_id,
            "message": f"未找到工单 {ticket_id}，请确认工单号是否正确。",
        }
    return {"found": True, "ticket": ticket}


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "get_ticket":
        return get_ticket(str(arguments.get("ticket_id", "")))
    return {"error": f"未知工具: {name}"}


def tool_definitions() -> list[dict[str, Any]]:
    return [GET_TICKET_TOOL]
