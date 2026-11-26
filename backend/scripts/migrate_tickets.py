"""把 backend/data/tickets.json 迁移到 PostgreSQL（幂等 upsert）。

用法：
    cd backend
    python scripts/migrate_tickets.py

迁移后会把 `ticket_seq` 对齐到现有最大工单号，保证新建工单的编号不重复。
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.db.pool import close_pool, get_pool  # noqa: E402


async def main() -> None:
    path = get_settings().tickets_path
    items = json.loads(path.read_text(encoding="utf-8"))
    if not items:
        print(f"没有可迁移的数据：{path}")
        sys.exit(1)

    pool = await get_pool()
    for item in items:
        # asyncpg 绑定参数时不会对字符串做隐式时间转换，必须传 datetime 对象
        created_at = datetime.fromisoformat(item["created_at"])
        updated_at = datetime.fromisoformat(item["updated_at"])
        await pool.execute(
            """
            INSERT INTO tickets
                (id, title, status, contact, description, priority, assignee,
                 created_at, updated_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (id) DO UPDATE SET
                title       = EXCLUDED.title,
                status      = EXCLUDED.status,
                contact     = EXCLUDED.contact,
                description = EXCLUDED.description,
                priority    = EXCLUDED.priority,
                assignee    = EXCLUDED.assignee,
                updated_at  = EXCLUDED.updated_at
            """,
            item["id"],
            item["title"],
            item["status"],
            item["contact"],
            item["description"],
            item["priority"],
            item.get("assignee"),
            created_at,
            updated_at,
        )

    # 对齐 sequence：现有最大号之后才开始发新号
    max_no = max(int(t["id"].split("-", 1)[1]) for t in items)
    await pool.execute("SELECT setval('ticket_seq', $1, true)", max_no)

    count = await pool.fetchval("SELECT count(*) FROM tickets")
    print(f"迁移完成：库中共 {count} 条工单")
    print(f"ticket_seq 已对齐到 {max_no}，下一张新工单号将是 T-{max_no + 1}")
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
