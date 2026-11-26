"""工单工具：get_ticket（查）与 create_ticket（建，两阶段 HITL 的第一阶段）。

create_ticket 只生成「待确认提案」，不写库；用户在前端确认后由
`POST /api/tickets/confirm` 真正 INSERT。
"""
from __future__ import annotations

from typing import Any

from app.db import tickets_repo
from app.services.ticket_proposals import create_proposal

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

CREATE_TICKET_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "create_ticket",
        "description": (
            "创建售后工单。调用前必须已经向用户收集齐三项信息：问题标题、问题详细描述、用户联系方式。"
            "该工具只生成「待确认提案」，不会立即写入数据库；需要用户在前端确认后才会真正创建。"
            "信息不全时不要调用，应先向用户追问。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "问题标题，例如「空调不制冷」"},
                "description": {"type": "string", "description": "问题详细描述，包含现象与已尝试的处理"},
                "contact": {"type": "string", "description": "用户联系电话"},
                "priority": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "description": "优先级，默认 medium",
                },
            },
            "required": ["title", "description", "contact"],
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


async def execute_create_ticket(arguments: dict[str, Any]) -> dict[str, Any]:
    """执行 create_ticket：校验必填项 → 生成待确认提案（不写库）。"""
    title = str(arguments.get("title", "")).strip()
    description = str(arguments.get("description", "")).strip()
    contact = str(arguments.get("contact", "")).strip()
    priority = str(arguments.get("priority", "medium")).strip().lower() or "medium"

    missing = [
        name
        for name, value in (("title", title), ("description", description), ("contact", contact))
        if not value
    ]
    if missing:
        return {
            "status": "missing_fields",
            "missing": missing,
            "message": "缺少必填信息，请先向用户补充后再调用。",
        }

    if priority not in ("low", "medium", "high"):
        priority = "medium"

    proposal = create_proposal(
        title=title,
        description=description,
        contact=contact,
        priority=priority,
    )
    return {
        "status": "pending_confirmation",
        **proposal,
        "message": "已生成待确认工单，请告知用户在前端确认后再提交。",
    }


def tool_definitions() -> list[dict[str, Any]]:
    return [GET_TICKET_TOOL, CREATE_TICKET_TOOL]
