"""建单提案的短期存储（两阶段 HITL 的第一阶段）。

模型调用 `create_ticket` 时**只生成提案、不写库**；用户在前端确认后才真正 INSERT。

设计要点：
- 提案存内存（单进程有效），带 TTL，重启丢失 —— 演示场景可接受，正式环境应换 Redis。
- `pop_proposal` 取出即删除，防止同一提案被重复确认（幂等保护）。
"""
from __future__ import annotations

import time
import uuid
from typing import Any

_TTL_SECONDS = 600  # 提案有效期 10 分钟
_proposals: dict[str, dict[str, Any]] = {}


def _cleanup() -> None:
    """清理过期提案，避免内存无限增长。"""
    now = time.monotonic()
    expired = [k for k, v in _proposals.items() if now - v["created_at"] > _TTL_SECONDS]
    for key in expired:
        _proposals.pop(key, None)


def create_proposal(
    *,
    title: str,
    description: str,
    contact: str,
    priority: str,
) -> dict[str, Any]:
    """登记一个待确认的建单提案，返回带 proposal_id 的参数副本。"""
    _cleanup()
    proposal_id = uuid.uuid4().hex[:12]
    payload = {
        "title": title,
        "description": description,
        "contact": contact,
        "priority": priority,
    }
    _proposals[proposal_id] = {"payload": payload, "created_at": time.monotonic()}
    return {"proposal_id": proposal_id, **payload}


def pop_proposal(proposal_id: str) -> dict[str, Any] | None:
    """取出并删除提案；不存在或已过期返回 None（用于「确认」接口）。"""
    _cleanup()
    entry = _proposals.pop(proposal_id, None)
    if entry is None:
        return None
    if time.monotonic() - entry["created_at"] > _TTL_SECONDS:
        return None
    return entry["payload"]


def drop_proposal(proposal_id: str) -> bool:
    """删除提案（用于「取消」接口）；返回是否真的删掉了一个。"""
    _cleanup()
    return _proposals.pop(proposal_id, None) is not None


def pending_count() -> int:
    """当前未确认的提案数（调试/演示用）。"""
    _cleanup()
    return len(_proposals)
