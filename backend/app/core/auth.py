"""演示访问控制：密码换 token + 每日配额（按访问者 + 全站两层限额）。

设计取舍：
- **token 存内存 + TTL 24 小时**：服务重启后需重新登录，演示场景可接受；
  正式环境应放 Redis（与建单提案同一个理由）。
- **配额按「访问者 IP」计，不按 token 计**：否则反复登录换新 token 就能绕过
  每日限额。登录只负责「认证」，额度跟着人（IP）走。
- **配额按自然日重置**，状态持久化到 `logs/quota.json`，容器重启不会清零。
- **不在后端做 IP 限流**：外层 Nginx 已有 `limit_req`（每 IP 30 次/分钟），
  重复实现没有收益；后端只负责「认证」与「额度」。
- `demo_password` 为空时**整体跳过认证**（本地开发无感）。
"""
from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import get_settings
from app.core.observability import LOG_DIR

LOCAL_TZ = timezone(timedelta(hours=8))
TOKEN_TTL_SECONDS = 24 * 3600
QUOTA_FILE = LOG_DIR / "quota.json"

# token -> 过期时间（epoch 秒）
_tokens: dict[str, float] = {}


def auth_enabled() -> bool:
    """配置了演示密码才启用认证。"""
    return bool(get_settings().demo_password)


def client_key(request) -> str:
    """取访问者标识：优先 Nginx 回传的 X-Real-IP，退化为直连地址。

    Nginx 用 `proxy_set_header X-Real-IP $remote_addr` 覆盖该头，客户端无法伪造。
    """
    forwarded = request.headers.get("x-real-ip")
    if not forwarded:
        xff = request.headers.get("x-forwarded-for", "")
        forwarded = xff.split(",")[0].strip() if xff else ""
    if forwarded:
        return forwarded
    return request.client.host if request.client else "-"


def _today() -> str:
    return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")


def _cleanup_tokens() -> None:
    now = time.time()
    for token in [t for t, exp in _tokens.items() if exp <= now]:
        _tokens.pop(token, None)


def login(password: str) -> str | None:
    """校验密码，成功返回新 token，失败返回 None。"""
    cfg = get_settings()
    if not cfg.demo_password or not password:
        return None
    # 恒定时间比较，避免时序侧信道
    if not secrets.compare_digest(password, cfg.demo_password):
        return None
    _cleanup_tokens()
    token = secrets.token_urlsafe(32)
    _tokens[token] = time.time() + TOKEN_TTL_SECONDS
    return token


def verify(token: str) -> bool:
    _cleanup_tokens()
    expires_at = _tokens.get(token)
    return bool(expires_at and expires_at > time.time())


# ---------------- 配额（按访问者 IP）----------------

def _load_quota() -> dict[str, Any]:
    try:
        data = json.loads(QUOTA_FILE.read_text(encoding="utf-8"))
        if data.get("date") == _today():
            return data
    except (OSError, json.JSONDecodeError):
        pass
    # 新的一天（或文件损坏）：从零开始
    return {"date": _today(), "global": 0, "clients": {}}


def _save_quota(data: dict[str, Any]) -> None:
    try:
        QUOTA_FILE.parent.mkdir(parents=True, exist_ok=True)
        QUOTA_FILE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        # 配额文件写不了也不能让对话失败；代价是重启后计数可能回退
        pass


def quota_left(client: str) -> dict[str, int]:
    """返回该访问者与全站今日剩余额度。"""
    cfg = get_settings()
    data = _load_quota()
    used = int(data["clients"].get(client, 0))
    return {
        "client_left": max(0, cfg.daily_chat_quota - used),
        "global_left": max(0, cfg.global_daily_quota - int(data["global"])),
    }


def consume(client: str) -> tuple[bool, str]:
    """消耗一次对话额度。返回 (是否允许, 拒绝原因)。"""
    cfg = get_settings()
    data = _load_quota()

    if int(data["global"]) >= cfg.global_daily_quota:
        return False, "今日演示总配额已用完，请明天再试"
    used = int(data["clients"].get(client, 0))
    if used >= cfg.daily_chat_quota:
        return False, f"今日个人演示额度（{cfg.daily_chat_quota} 次）已用完，请明天再试"

    data["clients"][client] = used + 1
    data["global"] = int(data["global"]) + 1
    _save_quota(data)
    return True, ""
