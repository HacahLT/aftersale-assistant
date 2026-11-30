"""向量检索（第 2 周）+ 混合检索（第 3 周）。

混合检索的两条路：
- 向量路：语义相似，召回「意思像」的片段
- 关键词路：字面命中（故障码/型号/专有名词），召回「字面像」的片段

融合方式（第 3 周定稿）：**cos 为主 + 关键词加成**
    最终分 = cos + hybrid_kw_bonus * kw_norm        (上限 1.0)
    kw_norm = 本条 ts_rank / 本轮关键词结果的最大 ts_rank

为什么不用 RRF：RRF 只按名次算分，会得出「cos 0.63 排在 cos 0.62 后面」这种
反直觉结果；加权平均又会压低单路命中的分数。加分制保证「单路不挨罚、双路有加分」，
且排序依据与展示分数是同一个值。
"""
from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.db.pool import get_pool
from app.services.embeddings import embed_texts
from app.services.tokenize import to_tsquery_string, tokenize


def _vec_to_str(vec: list[float]) -> str:
    return "[" + ",".join(str(x) for x in vec) + "]"


def _hybrid_fuse(
    vec_rows: list[Any],
    kw_rows: list[Any],
    *,
    limit: int,
    kw_bonus: float,
) -> list[dict[str, Any]]:
    """合并两路召回结果，按 cos + 关键词加成 排序。"""
    candidates: dict[int, dict[str, Any]] = {}

    for row in vec_rows:
        candidates.setdefault(row["chunk_id"], dict(row))

    kw_max = max((float(row["kw_rank"]) for row in kw_rows), default=0.0)
    for row in kw_rows:
        item = candidates.setdefault(row["chunk_id"], dict(row))
        item["kw_rank"] = float(row["kw_rank"])

    for item in candidates.values():
        cos = max(0.0, float(item.get("vec_score") or 0.0))
        kw_rank = float(item.get("kw_rank") or 0.0)
        kw_norm = (kw_rank / kw_max) if kw_max > 0 else 0.0
        item["kw_norm"] = round(kw_norm, 4)
        item["cos"] = round(cos, 4)
        item["score"] = round(min(1.0, cos + kw_bonus * kw_norm), 4)

    ranked = sorted(
        candidates.values(),
        key=lambda x: (x["score"], x["chunk_id"]),
        reverse=True,
    )
    return ranked[:limit]


async def search(
    query: str,
    *,
    top_k: int | None = None,
    recall_k: int | None = None,
) -> list[dict[str, Any]]:
    """混合检索：向量召回 + 关键词召回 → cos + 关键词加成 → Top-K。"""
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

    # 关键词路：jieba 不可用、全是停用词、或显式关闭混合检索时跳过（降级为纯向量）
    tsquery = ""
    kw_rows: list[Any] = []
    if cfg.enable_hybrid:
        tsquery = to_tsquery_string(tokenize(query))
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

    return _hybrid_fuse(vec_rows, kw_rows, limit=k, kw_bonus=cfg.hybrid_kw_bonus)
