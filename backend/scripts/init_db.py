"""初始化数据库：执行 schema.sql（幂等，可重复执行）。

用法：python scripts/init_db.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

import asyncpg  # noqa: E402

from app.core.config import get_settings  # noqa: E402

SCHEMA = ROOT / "app" / "db" / "schema.sql"


async def main() -> None:
    settings = get_settings()
    if not settings.database_url:
        print("错误：未配置 DATABASE_URL（请在 .env 中设置）")
        sys.exit(1)

    sql = SCHEMA.read_text(encoding="utf-8")
    conn = await asyncpg.connect(settings.database_url)
    try:
        await conn.execute(sql)  # 多语句 DDL，asyncpg 走 simple protocol
    finally:
        await conn.close()
    print("init_db OK：documents / chunks 表与索引已就绪")


if __name__ == "__main__":
    asyncio.run(main())
