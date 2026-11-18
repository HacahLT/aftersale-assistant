"""单独验证 embedding 配置：读 .env 的 key/base_url/model，调一次 bge-m3。

用法：
    cd backend
    python scripts/test_embedding.py

用途：入库前先确认硅基流动 Key 有效，避免 ingest 跑到一半才报 401。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from openai import AsyncOpenAI  # noqa: E402

from app.core.config import get_settings  # noqa: E402


async def main() -> None:
    cfg = get_settings()
    if not cfg.embedding_api_key:
        print("未配置 EMBEDDING_API_KEY，请在 .env 中设置")
        sys.exit(1)

    client = AsyncOpenAI(
        api_key=cfg.embedding_api_key,
        base_url=cfg.embedding_base_url,
    )
    resp = await client.embeddings.create(
        model=cfg.embedding_model,
        input=["测试文本"],
    )
    dim = len(resp.data[0].embedding)
    print(f"OK  dim={dim}  model={cfg.embedding_model}")
    if dim != cfg.embedding_dim:
        print(
            f"警告：返回维度 {dim} 与配置 embedding_dim={cfg.embedding_dim} 不一致，"
            "请检查 .env 或 schema.sql 的 vector(N)。"
        )


if __name__ == "__main__":
    asyncio.run(main())
