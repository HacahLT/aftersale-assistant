"""入库：解析 Markdown → 分块 → 向量化 → 写 documents/chunks。"""
from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings
from app.db.pool import get_pool
from app.services.chunking import chunk_markdown
from app.services.embeddings import embed_texts
from app.services.tokenize import to_tsvector_text

SUPPORTED_EXTS = {".md", ".markdown", ".txt"}


def derive_title(source: str) -> str:
    """从文件名推导标题：'01-保修政策.md' -> '保修政策'。"""
    stem = Path(source).stem
    head, sep, tail = stem.partition("-")
    if sep and head.isdigit():
        return tail.strip() or stem
    return stem


def _vec_to_str(vec: list[float]) -> str:
    # float 用 str() 做 round-trip，避免丢精度；Postgres 端 `$4::vector` 解析
    return "[" + ",".join(str(x) for x in vec) + "]"


async def ingest_text(
    *,
    title: str,
    source: str,
    text: str,
    doc_type: str | None = None,
) -> int:
    """入库一篇文档，返回 chunk 数；同 source 重复导入会整体覆盖（幂等）。

    流程：分块 → 批量向量化（网络调用，放在事务外）→ 一个事务写库。
    """
    cfg = get_settings()
    pool = await get_pool()

    chunks = chunk_markdown(
        text,
        title=title,
        chunk_size=cfg.chunk_size,
        chunk_overlap=cfg.chunk_overlap,
    )
    if not chunks:
        return 0

    vectors = await embed_texts(chunks)

    async with pool.acquire() as conn:
        async with conn.transaction():
            doc_id = await conn.fetchval(
                "INSERT INTO documents (title, source, doc_type) VALUES ($1, $2, $3) "
                "ON CONFLICT (source) DO UPDATE SET title = EXCLUDED.title, "
                "doc_type = EXCLUDED.doc_type RETURNING id",
                title,
                source,
                doc_type,
            )
            # 幂等：先删该文档旧 chunk，再整体重插
            await conn.execute("DELETE FROM chunks WHERE document_id = $1", doc_id)
            # tsv 由应用层 jieba 分词后写入（Postgres 默认分词器不切中文）
            await conn.executemany(
                "INSERT INTO chunks (document_id, seq, content, embedding, tsv) "
                "VALUES ($1, $2, $3, $4::vector, to_tsvector('simple', $5))",
                [
                    (
                        doc_id,
                        i + 1,
                        chunks[i],
                        _vec_to_str(vectors[i]),
                        to_tsvector_text(chunks[i]),
                    )
                    for i in range(len(chunks))
                ],
            )
    return len(chunks)


async def ingest_file(path: Path) -> int:
    """入库一个 md/txt 文件。"""
    if path.suffix.lower() not in SUPPORTED_EXTS:
        raise ValueError(f"不支持的文件类型: {path.suffix}（仅支持 md/txt）")

    text = path.read_text(encoding="utf-8")
    return await ingest_text(
        title=derive_title(path.name),
        source=path.name,
        text=text,
        # doc_type 留待第 3 周元数据过滤时再定（分类映射），当前置空
        doc_type=None,
    )
