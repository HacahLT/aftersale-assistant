"""PostgreSQL 连接池（asyncpg），按需创建、全局复用。"""
from __future__ import annotations

import asyncpg

from app.core.config import get_settings

_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    """返回全局连接池；首次调用时才真正连库（惰性创建）。"""
    global _pool
    if _pool is None:
        settings = get_settings()
        if not settings.database_url:
            raise RuntimeError("未配置 DATABASE_URL，请在 .env 中设置。")
        _pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=1,
            max_size=5,
            command_timeout=30,
            # 公网连库时空闲连接易被中间设备掐断，超时回收旧连接
            max_inactive_connection_lifetime=300,
        )
    return _pool


async def close_pool() -> None:
    """关闭连接池（应用停机时调用）。"""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
