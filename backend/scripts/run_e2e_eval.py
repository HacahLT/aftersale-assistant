"""端到端评测：调用 `POST /api/chat` 跑完整对话，判「模型最终回答是否合格」。

与 `run_retrieval_eval.py` 的区别：
- 那个只测**检索层**（embeddings + 检索 + 拒答判定），不调对话模型
- 这个测**整条链路**：模型选工具 → 工具执行 → 最终回答，能发现「检索对了但模型答歪了」

前提：后端已启动 + SSH 隧道开着。
用法：
    cd backend
    python scripts/run_e2e_eval.py                        # 全部 42 题
    python scripts/run_e2e_eval.py --type knowledge       # 只跑某一类
    python scripts/run_e2e_eval.py --base-url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

# 重定向到文件时 Python 会用系统默认编码（中文 Windows 是 GBK），统一改成 UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CASES_PATH = ROOT / "data" / "eval" / "manual_cases.jsonl"

# 应拒答类：模型只要明确承认「知识库没有」，即使附带相关参考也算正确
DISCLAIMER_PHRASES = (
    "知识库没有",
    "知识库未",
    "知识库暂无",
    "未覆盖",
    "没有关于",
    "没有相关",
    "无法给出准确",
    "无法准确回答",
    "无法回答",
    "暂无相关",
    "建议咨询人工客服",
    "建议联系人工客服",
    "建议转人工",
)


def load_cases() -> list[dict[str, Any]]:
    raw = CASES_PATH.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


async def chat_once(client: httpx.AsyncClient, base_url: str, query: str) -> dict[str, Any]:
    """跑一次完整对话，收集 SSE 事件里的关键信息。"""
    started = time.monotonic()
    answer_parts: list[str] = []
    tool_calls: list[str] = []
    citations = 0
    rejected = False
    reject_reason = ""
    missing_fields = False
    first_token_ms: int | None = None
    error: str | None = None

    body = {"messages": [{"role": "user", "content": query}]}

    async with client.stream("POST", f"{base_url}/api/chat", json=body) as resp:
        if resp.status_code != 200:
            text = await resp.aread()
            raise RuntimeError(f"HTTP {resp.status_code}: {text[:200]!r}")

        event = ""
        async for line in resp.aiter_lines():
            if not line.strip():
                continue
            if line.startswith("event:"):
                event = line[len("event:"):].strip()
                continue
            if not line.startswith("data:"):
                continue
            try:
                data = json.loads(line[len("data:"):].strip())
            except json.JSONDecodeError:
                continue

            if event == "token":
                if first_token_ms is None:
                    first_token_ms = int((time.monotonic() - started) * 1000)
                answer_parts.append(data.get("content", ""))
            elif event == "tool_call":
                tool_calls.append(data.get("name", ""))
            elif event == "citation":
                citations += 1
            elif event == "tool_result":
                result = data.get("result") or {}
                if result.get("found") is False:
                    rejected = True
                    reject_reason = result.get("reason") or ""
                if result.get("status") == "missing_fields":
                    missing_fields = True
            elif event == "error":
                error = data.get("message", "")

    elapsed_ms = int((time.monotonic() - started) * 1000)
    return {
        "answer": "".join(answer_parts),
        "tools": tool_calls,
        "citations": citations,
        "rejected": rejected,
        "reject_reason": reject_reason,
        "missing_fields": missing_fields,
        "elapsed_ms": elapsed_ms,
        "first_token_ms": first_token_ms,
        "error": error,
    }


def judge(case: dict[str, Any], run: dict[str, Any]) -> tuple[str, str]:
    """判定单题结果，返回 (结论, 备注)。"""
    ctype = case["type"]
    answer = run["answer"]
    tools = run["tools"]

    if run["error"]:
        return "出错", run["error"][:60]

    if ctype == "knowledge":
        if "search_knowledge" not in tools:
            return "未检索", f"工具:{tools}"
        if run["rejected"]:
            return "误拒", f"reason={run['reject_reason']}"
        kws = case.get("expect_answer_contains") or []
        if kws and not any(k in answer for k in kws):
            return "答错", f"未命中关键词 {kws}"
        return "OK", ""

    if ctype == "reject":
        if run["rejected"]:
            return "OK", ""
        # 即使检索到并给了参考内容，只要模型明确承认「知识库没有/无法回答」，就算正确拒答
        if any(p in answer for p in DISCLAIMER_PHRASES):
            return "OK", "明确声明未覆盖"
        if "search_knowledge" not in tools:
            # 没检索直接拒答，也达到了「不瞎编」的目标
            return "OK", "未检索直接拒答"
        return "漏拒", "检索后直接作答，未声明未覆盖"

    if ctype == "ticket":
        expect = str(case.get("expect_tool", "")).split("|")
        if "ask" in expect:
            # 没给工单号的场景：正确行为是追问单号，而不是盲目调用 get_ticket
            if "get_ticket" in tools:
                return "不该查", f"应追问单号，实际调用 {tools}"
            kws_ask = case.get("expect_answer_contains") or []
            if kws_ask and not any(k in answer for k in kws_ask):
                return "追问不到位", f"未命中 {kws_ask}"
            return "OK", "追问工单号"
        if "get_ticket" not in tools:
            return "未查", f"工具:{tools}"
        kws = case.get("expect_answer_contains") or []
        if kws and not any(k in answer for k in kws):
            return "答错", f"未命中关键词 {kws}"
        return "OK", ""

    if ctype == "create":
        expect = str(case.get("expect_tool", "")).split("|")
        hit = [t for t in expect if t and t in tools]
        if hit:
            return "OK", ""
        if "ask" in expect and "create_ticket" not in tools:
            return "OK", "追问（未直接建单）"
        if run["missing_fields"]:
            return "OK", "工具报缺字段后追问"
        return "未按预期", f"期望 {expect}，实际工具 {tools}"

    return "未知类型", ctype


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--type", default=None, help="只跑某一类（knowledge/reject/ticket/create）")
    args = parser.parse_args()

    cases = load_cases()
    if args.type:
        cases = [c for c in cases if c["type"] == args.type]

    print(f"共 {len(cases)} 题，目标 {args.base_url}\n")

    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0)) as client:
        for case in cases:
            try:
                run = await chat_once(client, args.base_url, case["query"])
                mark, note = judge(case, run)
            except Exception as exc:  # noqa: BLE001 - 单题失败不影响整体
                run = {"tools": [], "elapsed_ms": 0, "first_token_ms": None, "answer": ""}
                mark, note = "出错", str(exc)[:80]

            results.append({"case": case, "run": run, "mark": mark, "note": note})
            status = "OK" if mark == "OK" else f"FAIL:{mark}"
            print(
                f"[{case['id']:<3} {case['type']:<9}] {case['query'][:28]:<30}"
                f" {status:<10} {run['elapsed_ms']:>6}ms  工具:{','.join(run['tools']) or '-'}"
                + (f"  {note}" if note else "")
            )

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 70)
    print("汇总")
    print("=" * 70)

    by_type: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        by_type.setdefault(r["case"]["type"], []).append(r)

    labels = {
        "knowledge": "知识问答",
        "reject": "应拒答",
        "ticket": "查工单",
        "create": "建单",
    }
    total_ok = 0
    for ctype, rows in by_type.items():
        ok = sum(1 for r in rows if r["mark"] == "OK")
        total_ok += ok
        rate = ok / len(rows) * 100
        print(f"{labels.get(ctype, ctype):<8} {ok}/{len(rows)}  = {rate:5.1f}%")

    all_rate = total_ok / len(results) * 100 if results else 0
    print(f"\n整体通过率：{total_ok}/{len(results)} = {all_rate:.1f}%")

    elapsed = [r["run"]["elapsed_ms"] for r in results if r["run"].get("elapsed_ms")]
    firsts = [r["run"]["first_token_ms"] for r in results if r["run"].get("first_token_ms")]
    if elapsed:
        print(f"总耗时：平均 {sum(elapsed) / len(elapsed):.0f}ms，最大 {max(elapsed)}ms")
    if firsts:
        print(f"首 token：平均 {sum(firsts) / len(firsts):.0f}ms，最大 {max(firsts)}ms")

    fails = [r for r in results if r["mark"] != "OK"]
    if fails:
        print("\n未通过明细（附模型实际回答，便于区分「模型错」还是「判据错」）：")
        for r in fails:
            print(f"  {r['case']['id']} {r['case']['type']:<9} {r['case']['query']}")
            print(f"     → {r['mark']}  {r['note']}")
            answer = (r["run"].get("answer") or "").strip()
            print(f"     回答：{answer[:200]}{'…' if len(answer) > 200 else ''}")


if __name__ == "__main__":
    asyncio.run(main())
