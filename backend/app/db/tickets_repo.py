"""工单数据访问层（PostgreSQL）。

第 4 周把工单从 `data/tickets.json` 迁到 PG，这样 `create_ticket` 能真正写库、
能和知识库在同一个连接池里共用事务能力。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.db.pool import get_pool

_DATETIME_FIELDS = ("created_at", "updated_at")
# 业务数据按北京时间（+08:00）；asyncpg 取回的 timestamptz 是 UTC，需转回本地时区
LOCAL_TZ = timezone(timedelta(hours=8))


def _to_dict(row: Any) -> dict[str, Any]:
    """asyncpg Record → dict，时间字段转本地时区 ISO 字符串（便于 JSON 序列化给模型）。"""
    data = dict(row)
    for key in _DATETIME_FIELDS:
        value = data.get(key)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            data[key] = value.astimezone(LOCAL_TZ).isoformat()
    return data


async def get_ticket(ticket_id: str) -> dict[str, Any] | None:
    """按工单号查询；不存在返回 None。"""
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT * FROM tickets WHERE id = $1", ticket_id.strip().upper()
    )
    return _to_dict(row) if row else None


async def create_ticket(
    *,
    title: str,
    description: str,
    contact: str,
    priority: str = "medium",
) -> dict[str, Any]:
    """新建工单；工单号由 sequence 生成（T-1006 起），初始状态「待处理」。"""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO tickets (id, title, description, contact, priority, status)
        VALUES ('T-' || nextval('ticket_seq'), $1, $2, $3, $4, '待处理')
        RETURNING *
        """,
        title,
        description,
        contact,
        priority,
    )
    return _to_dict(row)


async def list_tickets(limit: int = 20) -> list[dict[str, Any]]:
    """最近创建的工单列表（演示/排查用）。"""
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT * FROM tickets ORDER BY created_at DESC LIMIT $1", limit
    )
    return [_to_dict(r) for r in rows]
