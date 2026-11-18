"""search_knowledge 工具：知识库检索。"""
from __future__ import annotations

from typing import Any

from app.services.retrieval import search

SEARCH_KNOWLEDGE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "search_knowledge",
        "description": (
            "在售后知识库中检索与用户问题相关的文档片段。"
            "当用户咨询产品使用、保修、退换货、故障处理、收费等知识类问题时调用。"
            "返回带编号的相关片段及其出处，请只依据这些片段回答。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "检索查询，例如「空调保修多久」「退换货条件」",
                }
            },
            "required": ["query"],
        },
    },
}


async def execute_search_knowledge(arguments: dict[str, Any]) -> dict[str, Any]:
    """执行 search_knowledge，返回带 [1..n] 编号的检索结果。"""
    query = str(arguments.get("query", "")).strip()
    if not query:
        return {"found": False, "results": [], "message": "query 不能为空"}

    chunks = await search(query)
    if not chunks:
        return {"found": False, "results": [], "message": "知识库未检索到相关内容"}

    results = []
    for i, c in enumerate(chunks, start=1):
        results.append(
            {
                "ref": i,
                "chunk_id": c["chunk_id"],
                "title": c["title"],
                "seq": c["seq"],
                "score": round(c["score"], 4),
                "content": c["content"],
            }
        )
    return {"found": True, "results": results}
