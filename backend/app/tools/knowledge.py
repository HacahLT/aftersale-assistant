"""search_knowledge 工具：知识库检索 + 拒答判定（第 3 周）。"""
from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.services.retrieval import search

SEARCH_KNOWLEDGE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "search_knowledge",
        "description": (
            "在售后知识库中检索与用户问题相关的文档片段。"
            "当用户咨询产品使用、保修、退换货、故障处理、收费等知识类问题时调用。"
            "返回带编号的相关片段及其出处；若知识库未覆盖该问题，会返回 found=false，"
            "此时应如实告知用户，不要编造。"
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


def assess_relevance(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """基于 cos 判定检索结果是否足以回答（第 3 周拒答策略）。

    判据设计（实测 15 条手测集得出，见 data/eval/manual_cases.jsonl）：
    - 用 cos 而非 score：关键词加分会把「字面命中但语义无关」的片段抬高
    - 用 max(cos) 而非 Top-1 的 cos：排序按 score，低 cos 块可能因加成排第一
    - 「首名领先度 lead」是关键信号：该答的问题总有一块明显更相关（lead 0.10+），
      不该答的问题所有片段只是同领域泛泛相关（lead 约 0.005）

    三段式：
      max_cos >= accept_cos            → 放行
      max_cos <  reject_cos            → 拒答
      灰色区间：lead >= min_lead 放行，否则拒答

    已知局限（评测发现）：语义相近但答案不存在的问题（如「你们的空调成本是多少」，
    知识库只有「收费标准」）可能因 cos 偏高漏拒。accept_cos 因此从 0.65 提到 0.68，
    但该区间仅 0.019 宽，属小样本拟合，题库扩充后需复核。
    """
    cfg = get_settings()
    if not chunks:
        return {"rejected": True, "reason": "empty", "max_cos": 0.0, "lead": 0.0}

    cos_values = sorted((float(c.get("cos") or 0.0) for c in chunks), reverse=True)
    max_cos = cos_values[0]
    second_cos = cos_values[1] if len(cos_values) > 1 else 0.0
    lead = max_cos - second_cos

    if max_cos < cfg.reject_cos:
        verdict = {"rejected": True, "reason": "low_relevance"}
    elif max_cos >= cfg.accept_cos:
        verdict = {"rejected": False, "reason": "strong"}
    elif lead >= cfg.min_lead:
        verdict = {"rejected": False, "reason": "clear_lead"}
    else:
        verdict = {"rejected": True, "reason": "ambiguous"}

    verdict["max_cos"] = round(max_cos, 4)
    verdict["lead"] = round(lead, 4)
    return verdict


async def execute_search_knowledge(arguments: dict[str, Any]) -> dict[str, Any]:
    """执行 search_knowledge：检索 → 拒答判定 → 返回带 [1..n] 编号的片段。"""
    query = str(arguments.get("query", "")).strip()
    if not query:
        return {"found": False, "reason": "empty_query", "results": [], "message": "query 不能为空"}

    chunks = await search(query)
    verdict = assess_relevance(chunks)

    if verdict["rejected"]:
        return {
            "found": False,
            "reason": verdict["reason"],
            "max_cos": verdict["max_cos"],
            "lead": verdict["lead"],
            "results": [],
            "message": "知识库未覆盖该问题，建议转人工客服或创建工单。",
        }

    # 相对保留：只把与最佳片段足够接近的片段喂给模型，滤掉弱相关噪声
    cfg = get_settings()
    keep_min = verdict["max_cos"] * cfg.keep_ratio
    kept = [c for c in chunks if float(c.get("cos") or 0.0) >= keep_min]

    results = []
    for i, c in enumerate(kept, start=1):
        results.append(
            {
                "ref": i,
                "chunk_id": c["chunk_id"],
                "title": c["title"],
                "seq": c["seq"],
                "score": round(float(c["score"]), 4),
                "cos": round(float(c["cos"]), 4),
                "content": c["content"],
            }
        )
    return {
        "found": True,
        "reason": verdict["reason"],
        "max_cos": verdict["max_cos"],
        "lead": verdict["lead"],
        "results": results,
    }
