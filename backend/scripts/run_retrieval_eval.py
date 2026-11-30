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
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--no-hybrid",
        action="store_true",
        help="关闭关键词路，只跑向量检索（对比实验用）",
    )
    args = parser.parse_args()

    cases = load_cases()
    cfg = get_settings()
    if args.no_hybrid:
        cfg.enable_hybrid = False
        print("[对比实验] 已关闭关键词检索，仅走向量路\n")
    else:
        print("[当前配置] 混合检索：向量路 + 关键词路\n")

    knowledge: list[dict[str, Any]] = []
    rejects: list[dict[str, Any]] = []
    skipped = 0

    for case in cases:
        ctype = case["type"]
        # ticket 走 get_ticket、create 走 create_ticket，都不属于知识库检索
        if ctype in ("ticket", "create"):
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
            # 期望文档在 Top-K 里排第几（用于「位置偏后」的定位）
            exp_rank = next((i for i, r in enumerate(results, start=1) if r["title"] in exp), None)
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
                "exp_rank": exp_rank,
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
            extra = ""
            if ctype == "knowledge" and mark == "位置偏后":
                extra = f"  ← 期望《{'/'.join(exp)}》排第 {exp_rank}"
            print(
                f"[{label}] {case['query']}\n"
                f"    Top1: {top['title']} #{top['seq']}  "
                f"top1_cos={top['cos']:.4f}  max_cos={verdict['max_cos']:.4f}  "
                f"lead={verdict['lead']:.4f}  "
                f"判定={verdict_label}  → {mark}{extra}"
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
    print(f"查工单 + 建单 {skipped} 题：跳过（分别走 get_ticket / create_ticket，留给端到端评测）")

    # ---------------- 阈值校准 ----------------
    # 三段式判据下，cos 维度**不要求**该答题与应拒题完全分开：
    #   - cos 很高的该答题走 accept_cos 直接放行
    #   - cos 处于灰色区间的题靠 lead 区分
    # 所以分三段检查：reject_cos 底线 / accept_cos 门槛 / 灰色区间 lead 可分性
    print("\n" + "=" * 60)
    print("阈值校准（三段式判据）")
    print("=" * 60)
    print(
        f"当前设置：reject_cos={cfg.reject_cos}  accept_cos={cfg.accept_cos}  "
        f"min_lead={cfg.min_lead}  keep_ratio={cfg.keep_ratio}"
    )

    if not (knowledge and rejects):
        print("缺少 knowledge 或 reject 类题目，无法给出校准建议")
        await close_pool()
        return

    # [1] reject_cos：必须低于所有该答题的 max_cos，否则该答题会被误拒
    k_min_cos = min(knowledge, key=lambda r: r["verdict"]["max_cos"])
    k_min_val = k_min_cos["verdict"]["max_cos"]
    ok1 = cfg.reject_cos < k_min_val
    print(
        f"\n[1] reject_cos 底线\n"
        f"    该答题 max_cos 最低 = {k_min_val:.4f}"
        f"（{k_min_cos['case']['id']} {k_min_cos['case']['query']}）\n"
        f"    reject_cos 须低于它，当前 {cfg.reject_cos} → "
        f"{'OK，余量 %.4f' % (k_min_val - cfg.reject_cos) if ok1 else '过高，会误拒该答题'}"
    )

    # [2] accept_cos：双边约束
    #     下界：必须高于所有应拒题的 max_cos（否则应拒题直接放行）
    #     上界：必须低于「lead 不足 min_lead 的该答题」的 max_cos（否则它们掉进灰色区间被误拒）
    r_max_cos = max(rejects, key=lambda r: r["verdict"]["max_cos"])
    r_max_val = r_max_cos["verdict"]["max_cos"]
    risky_k = [r for r in knowledge if r["verdict"]["lead"] < cfg.min_lead]
    if risky_k:
        k_up = min(risky_k, key=lambda r: r["verdict"]["max_cos"])
        upper_val = k_up["verdict"]["max_cos"]
        ok2 = r_max_val < cfg.accept_cos < upper_val
        print(
            f"\n[2] accept_cos 门槛（双边）\n"
            f"    下界 = 应拒题 max_cos 最高 = {r_max_val:.4f}"
            f"（{r_max_cos['case']['id']} {r_max_cos['case']['query']}）\n"
            f"    上界 = lead 不足 {cfg.min_lead} 的该答题 max_cos 最低 = {upper_val:.4f}"
            f"（{k_up['case']['id']} {k_up['case']['query']}）\n"
            f"    accept_cos 须落在 ({r_max_val:.4f}, {upper_val:.4f})，当前 {cfg.accept_cos} → "
            + (
                f"OK，距下界 {cfg.accept_cos - r_max_val:.4f} / 距上界 {upper_val - cfg.accept_cos:.4f}"
                f"（区间宽仅 {upper_val - r_max_val:.4f}）"
                if ok2
                else "超出区间，会直接放行应拒题或误拒该答题"
            )
        )
    else:
        print(
            f"\n[2] accept_cos 门槛\n"
            f"    应拒题 max_cos 最高 = {r_max_val:.4f}，accept_cos 须高于它，当前 {cfg.accept_cos} → "
            + ("OK" if cfg.accept_cos > r_max_val else "过低")
        )

    # [3] 灰色区间内的 lead：该答题必须有明显领先，应拒题则不能有
    grey_k = [r for r in knowledge if r["verdict"]["max_cos"] < cfg.accept_cos]
    grey_r = [r for r in rejects if r["verdict"]["max_cos"] >= cfg.reject_cos]
    print(f"\n[3] 灰色区间 lead 可分性")
    print(f"    进入灰色区间：该答 {len(grey_k)} 题，应拒 {len(grey_r)} 题")
    if grey_k and grey_r:
        k_lead_min = min(grey_k, key=lambda r: r["verdict"]["lead"])
        r_lead_max = max(grey_r, key=lambda r: r["verdict"]["lead"])
        lo, hi = r_lead_max["verdict"]["lead"], k_lead_min["verdict"]["lead"]
        ok3 = lo < cfg.min_lead <= hi
        print(
            f"    该答题 lead 最低 = {hi:.4f}（{k_lead_min['case']['id']}）\n"
            f"    应拒题 lead 最高 = {lo:.4f}（{r_lead_max['case']['id']}）"
        )
        if hi > lo:
            print(
                f"    建议 min_lead 落在 ({lo:.4f}, {hi:.4f}] 之间，当前 {cfg.min_lead} → "
                f"{'OK' if ok3 else '不在区间内，会误判'}"
                + (f"（距下界仅 {cfg.min_lead - lo:.4f}）" if ok3 and cfg.min_lead - lo < 0.02 else "")
            )
        else:
            print("    ⚠ lead 区间不成立：该答题的领先度还不如应拒题，cos/lead 无法区分")
    else:
        print("    灰色区间内题目不足（可能阈值设置使所有题都走了两端），无法验证 lead 判据")

    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
