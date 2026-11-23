"""命令行检索知识库：验证检索链路（第 3 周起为混合检索）。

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

from app.core.config import get_settings  # noqa: E402
from app.db.pool import close_pool  # noqa: E402
from app.services.retrieval import search  # noqa: E402
from app.services.tokenize import is_available, tokenize  # noqa: E402


async def main() -> None:
    if len(sys.argv) < 2:
        print('用法: python scripts/search_kb.py "查询文本"')
        sys.exit(1)
    query = sys.argv[1]

    if not is_available():
        print("[警告] 未安装 jieba，关键词路已降级（仅向量检索）。"
              "安装：python -m pip install jieba\n")

    tokens = tokenize(query)
    print(f"query: {query}")
    print(f"分词: {tokens}\n")

    results = await search(query)
    if not results:
        print("未检索到相关内容")
    else:
        cfg = get_settings()
        for i, r in enumerate(results, start=1):
            print(
                f"{i}. [相关度 {r['score']:.4f}] {r['title']} #{r['seq']} "
                f"(cos={r['cos']:.4f} 关键词={r['kw_norm']:.2f})"
            )
            print(f"    {r['content'][:120]}")
            print()
        if results[0]["cos"] < cfg.relevance_threshold:
            print(
                f"提示：Top1 余弦 {results[0]['cos']:.4f} "
                f"低于阈值 {cfg.relevance_threshold}，按拒答策略应判为「知识库未覆盖」"
            )
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
