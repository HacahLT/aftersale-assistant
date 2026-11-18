"""列出硅基流动账号下可用的 embedding/向量模型。

用法：
    cd backend
    python scripts/list_models.py            # 只看 embedding 类
    python scripts/list_models.py --all      # 列出全部模型
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from openai import OpenAI  # noqa: E402

from app.core.config import get_settings  # noqa: E402

EMBED_KEYWORDS = ("embed", "bge", "gte", "e5", "jina", "text2vec", "m3")


def main() -> None:
    show_all = "--all" in sys.argv
    cfg = get_settings()
    if not cfg.embedding_api_key:
        print("未配置 EMBEDDING_API_KEY")
        sys.exit(1)

    print(f"base_url = {cfg.embedding_base_url}")
    client = OpenAI(api_key=cfg.embedding_api_key, base_url=cfg.embedding_base_url)

    models = list(client.models.list())
    print(f"共 {len(models)} 个模型\n")
    for m in models:
        mid = m.id
        if show_all or any(k in mid.lower() for k in EMBED_KEYWORDS):
            print(mid)


if __name__ == "__main__":
    main()
