"""向量检索：query 向量化后，用余弦相似度取 Top-K 个 chunk。"""
from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.db.pool import get_pool
from app.services.embeddings import embed_texts


def _vec_to_str(vec: list[float]) -> str:
    return "[" + ",".join(str(x) for x in vec) + "]"


async def search(query: str, *, top_k: int | None = None) -> list[dict[str, Any]]:
    """检索与 query 最相似的 Top-K 个 chunk，返回带标题/序号/相似度的片段。"""
    cfg = get_settings()
    k = top_k or cfg.top_k
    pool = await get_pool()

    [vec] = await embed_texts([query])

    rows = await pool.fetch(
        """
        SELECT c.id AS chunk_id,
               c.document_id,
               d.title,
               c.seq,
               c.content,
               1 - (c.embedding <=> $1::vector) AS score
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        ORDER BY c.embedding <=> $1::vector
        LIMIT $2
        """,
        _vec_to_str(vec),
        k,
    )
    return [dict(r) for r in rows]
