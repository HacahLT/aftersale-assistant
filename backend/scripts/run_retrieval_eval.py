"""检索层评测：跑手测集，量检索命中率并校准拒答阈值。

用法：
    cd backend
    python scripts/run_retrieval_eval.py

说明：
- 只调用 embedding（bge-m3），不调对话模型，成本低、跑得快。
- `ticket` 类题目不走知识库（应该走 get_ticket），本脚本跳过，留给端到端评测。
- 输出三类结果：逐题明细、汇总指标、阈值校准建议。
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.db.pool import close_pool  # noqa: E402
from app.services.retrieval import search  # noqa: E402
from app.tools.knowledge import assess_relevance  # noqa: E402

CASES_PATH = ROOT / "data" / "eval" / "manual_cases.jsonl"


def load_cases() -> list[dict[str, Any]]:
    raw = CASES_PATH.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def expected_docs(case: dict[str, Any]) -> list[str]:
    exp = case.get("expect_doc")
    if not exp:
        return []
    return [exp] if isinstance(exp, str) else list(exp)


async def main() -> None:
    cases = load_cases()
    cfg = get_settings()

    knowledge: list[dict[str, Any]] = []
    rejects: list[dict[str, Any]] = []
    skipped = 0

    for case in cases:
        ctype = case["type"]
        if ctype == "ticket":
            skipped += 1
            continue

        results = await search(case["query"])
        verdict = assess_relevance(results)
        top = results[0] if results else None
        titles = [r["title"] for r in results]
        exp = expected_docs(case)

        if ctype == "knowledge":
            hit_top1 = bool(top and top["title"] in exp)
            hit_topk = any(t in exp for t in titles)
            if verdict["rejected"]:
                mark = "误拒"
            elif hit_top1:
                mark = "OK"
            elif hit_topk:
                mark = "位置偏后"
            else:
                mark = "检索错"
            row = {
                "case": case,
                "mark": mark,
                "top": top,
                "hit_top1": hit_top1,
                "hit_topk": hit_topk,
                "verdict": verdict,
            }
            knowledge.append(row)
        else:  # reject
            mark = "OK" if verdict["rejected"] else "漏拒"
            row = {"case": case, "mark": mark, "top": top, "verdict": verdict}
            rejects.append(row)

        # 逐题明细
        label = f"{case['id']} {ctype:<9}"
        verdict_label = f"{'拒答' if verdict['rejected'] else '放行'}({verdict['reason']})"
        if top is None:
            print(f"[{label}] {case['query']}")
            print("    无检索结果")
        else:
            print(
                f"[{label}] {case['query']}\n"
                f"    Top1: {top['title']} #{top['seq']}  "
                f"cos={top['cos']:.4f}  lead={verdict['lead']:.4f}  "
                f"判定={verdict_label}  → {mark}"
            )

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 60)
    print("汇总")
    print("=" * 60)

    k_ok = sum(1 for r in knowledge if r["mark"] == "OK")
    k_near = sum(1 for r in knowledge if r["mark"] == "位置偏后")
    k_wrong = sum(1 for r in knowledge if r["mark"] == "检索错")
    k_rejected = sum(1 for r in knowledge if r["mark"] == "误拒")
    r_ok = sum(1 for r in rejects if r["mark"] == "OK")
    r_miss = sum(1 for r in rejects if r["mark"] == "漏拒")

    if knowledge:
        print(
            f"知识类 {len(knowledge)} 题：Top1 命中 {k_ok}，"
            f"命中但排后 {k_near}，检索错 {k_wrong}，误拒 {k_rejected}"
        )
        print(f"   → Top1 命中率 {k_ok / len(knowledge) * 100:.1f}%")
    if rejects:
        print(f"应拒 {len(rejects)} 题：正确拒答 {r_ok}，漏拒 {r_miss}")
        print(f"   → 拒答率 {r_ok / len(rejects) * 100:.1f}%")
    print(f"查工单 {skipped} 题：跳过（走 get_ticket，留给端到端评测）")

    # ---------------- 阈值校准 ----------------
    print("\n" + "=" * 60)
    print("阈值校准")
    print("=" * 60)

    if knowledge and rejects:
        k_min = min(knowledge, key=lambda r: r["verdict"]["max_cos"])
        r_max = max(rejects, key=lambda r: r["verdict"]["max_cos"])
        print(
            f"该答题 max_cos 最低 = {k_min['verdict']['max_cos']:.4f}"
            f"（{k_min['case']['id']} {k_min['case']['query']}）"
        )
        print(
            f"应拒题 max_cos 最高 = {r_max['verdict']['max_cos']:.4f}"
            f"（{r_max['case']['id']} {r_max['case']['query']}）"
        )
        print(f"当前设置：reject_cos={cfg.reject_cos}  accept_cos={cfg.accept_cos}  "
              f"min_lead={cfg.min_lead}  keep_ratio={cfg.keep_ratio}")

        k_min_lead = min(knowledge, key=lambda r: r["verdict"]["lead"])
        r_max_lead = max(rejects, key=lambda r: r["verdict"]["lead"])
        print(
            f"\nlead：该答题最低 {k_min_lead['verdict']['lead']:.4f}"
            f"（{k_min_lead['case']['id']}），"
            f"应拒题最高 {r_max_lead['verdict']['lead']:.4f}"
            f"（{r_max_lead['case']['id']}）"
        )

        lo, hi = r_max["verdict"]["max_cos"], k_min["verdict"]["max_cos"]
        if hi > lo:
            print(f"\n建议 reject_cos 落在 ({lo:.4f}, {hi:.4f}) 之间，例如 {(lo + hi) / 2:.2f}")
        else:
            print(
                f"\n注意：区间不成立（该答题 {hi:.4f} <= 应拒题 {lo:.4f}），"
                "说明语料或模型有问题，单纯调阈值解决不了"
            )
    else:
        print("缺少 knowledge 或 reject 类题目，无法给出校准建议")

    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
