"""命令行检索知识库：验证检索链路。

用法：
    cd backend
    python scripts/search_kb.py "空调保修多久"
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from app.db.pool import close_pool  # noqa: E402
from app.services.retrieval import search  # noqa: E402


async def main() -> None:
    if len(sys.argv) < 2:
        print('用法: python scripts/search_kb.py "查询文本"')
        sys.exit(1)
    query = sys.argv[1]

    results = await search(query)
    if not results:
        print("未检索到相关内容")
    else:
        for r in results:
            print(f"[{r['score']:.4f}] {r['title']} #{r['seq']}")
            print(f"    {r['content'][:120]}")
            print()
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
