"""建单确认接口（两阶段 HITL 的第二阶段）。

模型只生成提案（`create_ticket` 工具），用户在前端点确认后才真正写库。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import tickets_repo
from app.services.ticket_proposals import drop_proposal, pending_count, pop_proposal

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


class ProposalRequest(BaseModel):
    proposal_id: str


@router.post("/confirm")
async def confirm(request: ProposalRequest) -> dict:
    """确认建单：取出提案并真正写入数据库。

    提案取出即删除，所以同一 proposal_id 重复调用会返回 404（幂等保护）。
    """
    payload = pop_proposal(request.proposal_id)
    if payload is None:
        raise HTTPException(
            status_code=404,
            detail="提案不存在、已确认过或已过期（有效期 10 分钟），请重新发起建单",
        )
    ticket = await tickets_repo.create_ticket(**payload)
    return {"ok": True, "ticket": ticket}


@router.post("/cancel")
async def cancel(request: ProposalRequest) -> dict:
    """取消建单：丢弃提案，不写库。"""
    dropped = drop_proposal(request.proposal_id)
    return {"ok": True, "cancelled": dropped}


@router.get("/pending")
async def pending() -> dict:
    """当前待确认提案数（调试/演示用）。"""
    return {"pending": pending_count()}
