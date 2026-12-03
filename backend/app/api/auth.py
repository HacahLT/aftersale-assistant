"""演示访问接口：登录换取 token、查询剩余额度。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.core import auth

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str


@router.post("/login")
async def login(request: LoginRequest, http_request: Request) -> dict:
    """用演示密码换取 token（有效期 24 小时）。"""
    token = auth.login(request.password)
    if token is None:
        raise HTTPException(status_code=401, detail="演示密码不正确")
    return {"token": token, **auth.quota_left(auth.client_key(http_request))}


@router.get("/status")
async def status(request: Request) -> dict:
    """查询当前访问者的剩余额度（中间件已校验 token）。"""
    return {"ok": True, **auth.quota_left(auth.client_key(request))}
