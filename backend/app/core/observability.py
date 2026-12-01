"""可观测性：request_id 贯穿全链路 + JSON Lines 日志 + token 估算。

设计取舍：
- **不引入 Langfuse 等外部服务**：单人项目多一个组件就多一套运维与账号成本。
  自建 request_id + 结构化日志，已能回答「这次为什么慢」「这个工具被调多少次」。
- 日志用 JSON Lines（一行一个事件）：便于 `grep` / `jq` / 脚本统计，也便于日后
  接 ELK、Langfuse 等系统而不改代码。
- token 用估算：DeepSeek 流式响应不一定返回 usage，按「中文 1.5 字/token、
  ASCII 4 字符/token」粗略折算，用于观察量级而非计费。
"""
from __future__ import annotations

import json
import os
import uuid
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LOCAL_TZ = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[3]  # 项目根
LOG_DIR = Path(os.getenv("LOG_DIR") or (ROOT / "logs"))
LOG_FILE = LOG_DIR / "app.jsonl"

# 全链路共享的请求 ID（同一请求内所有日志都带它）
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def new_request_id() -> str:
    return "req-" + uuid.uuid4().hex[:10]


def get_request_id() -> str:
    return request_id_var.get()


def set_request_id(request_id: str) -> None:
    request_id_var.set(request_id)


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数（中文 1.5 字/token，ASCII 4 字符/token）。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return int(cjk / 1.5 + other / 4)


def log_event(event: str, **fields: Any) -> None:
    """写一条结构化日志。日志失败绝不影响主流程。"""
    record: dict[str, Any] = {
        "ts": datetime.now(LOCAL_TZ).isoformat(timespec="milliseconds"),
        "request_id": get_request_id(),
        "event": event,
        **fields,
    }
    line = json.dumps(record, ensure_ascii=False)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        # 磁盘满 / 只读目录等：宁可丢日志也不能让对话失败
        pass
