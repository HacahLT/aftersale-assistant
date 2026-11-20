"""向量检索（第 2 周）+ 混合检索（第 3 周）。

第 3 周改动：向量路与关键词路各召回 recall_k 条，用 RRF 融合后取 top_k。
- 排序看 RRF 融合分（两路都排得靠前的片段更可信）
- 展示分仍用余弦相似度（前端显示成百分比，语义直观）
"""
from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.db.pool import get_pool
from app.services.embeddings import embed_texts
from app.services.tokenize import to_tsquery_string, tokenize


def _vec_to_str(vec: list[float]) -> str:
    return "[" + ",".join(str(x) for x in vec) + "]"


def _rrf_fuse(
    vec_rows: list[Any],
    kw_rows: list[Any],
    *,
    rrf_k: int,
    limit: int,
) -> list[dict[str, Any]]:
    """倒数排名融合：score = Σ 1/(rrf_k + rank)，两路同一片段累加。"""
    scores: dict[int, float] = {}
    merged: dict[int, dict[str, Any]] = {}

    for rank, row in enumerate(vec_rows, start=1):
        cid = row["chunk_id"]
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
        merged[cid] = dict(row)

    for rank, row in enumerate(kw_rows, start=1):
        cid = row["chunk_id"]
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
        merged.setdefault(cid, dict(row))

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit]

    results: list[dict[str, Any]] = []
    for cid, rrf_score in ranked:
        item = merged[cid]
        item["rrf_score"] = round(rrf_score, 6)
        item["score"] = round(float(item.get("vec_score") or 0.0), 4)
        results.append(item)
    return results


async def search(
    query: str,
    *,
    top_k: int | None = None,
    recall_k: int | None = None,
) -> list[dict[str, Any]]:
    """混合检索：向量召回 + 关键词召回 → RRF 融合 → Top-K。"""
    cfg = get_settings()
    k = top_k or cfg.top_k
    n = recall_k or cfg.recall_k
    pool = await get_pool()

    [vec] = await embed_texts([query])
    vec_s = _vec_to_str(vec)

    vec_rows = await pool.fetch(
        """
        SELECT c.id AS chunk_id,
               c.document_id,
               d.title,
               c.seq,
               c.content,
               1 - (c.embedding <=> $1::vector) AS vec_score
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        ORDER BY c.embedding <=> $1::vector
        LIMIT $2
        """,
        vec_s,
        n,
    )

    # 关键词路：jieba 不可用或全是停用词时跳过（降级为纯向量检索）
    tsquery = to_tsquery_string(tokenize(query))
    kw_rows: list[Any] = []
    if tsquery:
        kw_rows = await pool.fetch(
            """
            SELECT c.id AS chunk_id,
                   c.document_id,
                   d.title,
                   c.seq,
                   c.content,
                   1 - (c.embedding <=> $1::vector) AS vec_score,
                   ts_rank(c.tsv, to_tsquery('simple', $2)) AS kw_rank
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.tsv @@ to_tsquery('simple', $2)
            ORDER BY kw_rank DESC
            LIMIT $3
            """,
            vec_s,
            tsquery,
            n,
        )

    return _rrf_fuse(vec_rows, kw_rows, rrf_k=cfg.rrf_k, limit=k)
