"""知识库接口：上传与列表。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.db.pool import get_pool
from app.services.ingest import SUPPORTED_EXTS, derive_title, ingest_text

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.post("/upload")
async def upload(file: UploadFile = File(...)) -> dict[str, str | int]:
    name = file.filename or ""
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"仅支持 {', '.join(sorted(SUPPORTED_EXTS))} 文件",
        )

    raw = await file.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="文件需为 UTF-8 编码") from exc

    chunks = await ingest_text(title=derive_title(name), source=name, text=text)
    return {"source": name, "chunks": chunks}


@router.get("/documents")
async def list_documents() -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT d.id, d.title, d.source, d.doc_type, COUNT(c.id) AS chunks "
        "FROM documents d LEFT JOIN chunks c ON c.document_id = d.id "
        "GROUP BY d.id ORDER BY d.id"
    )
    return [dict(r) for r in rows]
