"""Embedding 客户端：调硅基流动 bge-m3 批量向量化（1024 维）。"""
from __future__ import annotations

import asyncio

from openai import AsyncOpenAI

from app.core.config import get_settings

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        cfg = get_settings()
        if not cfg.embedding_api_key:
            raise RuntimeError(
                "未配置 EMBEDDING_API_KEY（硅基流动 bge-m3），请在 .env 中设置。"
            )
        _client = AsyncOpenAI(
            api_key=cfg.embedding_api_key,
            base_url=cfg.embedding_base_url,
        )
    return _client


async def embed_texts(
    texts: list[str],
    *,
    batch_size: int = 16,
    max_retries: int = 3,
) -> list[list[float]]:
    """批量向量化，返回与输入等长的向量列表（每项为浮点数列表）。"""
    if not texts:
        return []

    cfg = get_settings()
    client = _get_client()
    out: list[list[float]] = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        for attempt in range(max_retries):
            try:
                resp = await client.embeddings.create(
                    model=cfg.embedding_model,
                    input=batch,
                )
                # 按 index 排序，防止某些服务端乱序返回
                items = sorted(resp.data, key=lambda d: d.index)
                out.extend([list(d.embedding) for d in items])
                break
            except Exception:  # noqa: BLE001 - 网络抖动重试
                if attempt == max_retries - 1:
                    raise
                await asyncio.sleep(2**attempt)  # 1s、2s 退避

    return out
