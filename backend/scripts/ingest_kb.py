"""批量导入 data/kb/*.md 到知识库。

用法：
    cd backend
    python scripts/ingest_kb.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from app.db.pool import close_pool  # noqa: E402
from app.services.ingest import ingest_file  # noqa: E402
from app.services.tokenize import is_available  # noqa: E402

KB_DIR = ROOT / "data" / "kb"


async def main() -> None:
    if not is_available():
        print(
            "[警告] 未安装 jieba：本次入库不会写入 tsv，关键词检索将失效。\n"
            "       安装后请重新执行本脚本：python -m pip install jieba\n"
        )

    files = sorted(KB_DIR.glob("*.md"))
    if not files:
        print(f"未找到语料：{KB_DIR}")
        sys.exit(1)

    total_chunks = 0
    for path in files:
        n = await ingest_file(path)
        total_chunks += n
        print(f"[ok] {path.name}: {n} chunks")
    print(f"\n共导入 {len(files)} 篇文档，{total_chunks} 个 chunk")
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
