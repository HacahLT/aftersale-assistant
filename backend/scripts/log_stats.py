"""日志统计：从 logs/app.jsonl 汇总请求、耗时、工具调用与 token。

用法：
    cd backend
    python scripts/log_stats.py                # 全量
    python scripts/log_stats.py --tail 200     # 只看最近 200 条事件

用途：没有任何外部监控服务时的最简「看板」——回答「今天多少请求、慢在哪、
哪个工具被调最多」。数据来自 `app/core/observability.py` 写的 JSON Lines 日志。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]  # backend/
sys.path.insert(0, str(ROOT))

from app.core.observability import LOG_FILE  # noqa: E402


def percentile(values: list[int], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(p / 100 * len(ordered) + 0.5)) - 1))
    return float(ordered[idx])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tail", type=int, default=0, help="只看最近 N 条事件")
    args = parser.parse_args()

    if not LOG_FILE.exists():
        print(f"没有日志文件：{LOG_FILE}")
        print("先启动后端并发一次对话，日志会自动生成。")
        return

    records: list[dict] = []
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    if args.tail:
        records = records[-args.tail:]

    if not records:
        print("日志为空")
        return

    print(f"日志文件：{LOG_FILE}")
    print(f"记录数：{len(records)}（{records[0]['ts']} ~ {records[-1]['ts']}）")

    events = Counter(r.get("event", "?") for r in records)

    # 请求与对话
    starts = events.get("request.start", 0)
    headers = [r for r in records if r.get("event") == "request.header"]
    chats = [r for r in records if r.get("event") == "chat.end"]
    chat_errors = [r for r in records if r.get("event") == "chat.error"]

    print("\n=== 请求 ===")
    print(f"请求数：{starts}    对话完成：{len(chats)}    对话失败：{len(chat_errors)}")
    if headers:
        hms = [int(r.get("header_ms") or 0) for r in headers]
        print(f"首字节（response header）：平均 {mean(hms):.0f}ms  P95 {percentile(hms, 95):.0f}ms")

    # 对话耗时
    if chats:
        total = [int(r.get("total_ms") or 0) for r in chats]
        print("\n=== 对话耗时 ===")
        print(
            f"平均 {mean(total) / 1000:.2f}s  "
            f"P50 {percentile(total, 50) / 1000:.2f}s  "
            f"P95 {percentile(total, 95) / 1000:.2f}s  "
            f"最大 {max(total) / 1000:.2f}s"
        )
        rounds = [int(r.get("rounds") or 0) for r in chats]
        print(f"平均工具轮次：{mean(rounds):.2f}")

    # LLM
    llms = [r for r in records if r.get("event") == "llm.call"]
    chat_starts = [r for r in records if r.get("event") == "chat.start"]
    if llms:
        ms = [int(r.get("elapsed_ms") or 0) for r in llms]
        tokens = sum(int(r.get("completion_tokens") or 0) for r in llms)
        prompts = sum(int(r.get("prompt_tokens") or 0) for r in chat_starts)
        print("\n=== LLM 调用 ===")
        print(f"次数：{len(llms)}    平均耗时 {mean(ms):.0f}ms")
        print(f"输出 token 合计（估算）：{tokens}    输入 token 合计（估算）：{prompts}")

    # 耗时构成：LLM 与工具各占多少（回答「慢在哪」）
    tools = [r for r in records if r.get("event") == "tool.call"]
    if chats and llms:
        chat_total = sum(int(r.get("total_ms") or 0) for r in chats)
        llm_total = sum(int(r.get("elapsed_ms") or 0) for r in llms)
        tool_total = sum(int(r.get("elapsed_ms") or 0) for r in tools) if tools else 0
        if chat_total > 0:
            print("\n=== 耗时构成 ===")
            print(
                f"LLM  {llm_total / 1000:>6.2f}s  占 {llm_total / chat_total * 100:>4.1f}%"
            )
            print(
                f"工具 {tool_total / 1000:>6.2f}s  占 {tool_total / chat_total * 100:>4.1f}%"
            )
            other = chat_total - llm_total - tool_total
            print(
                f"其他 {other / 1000:>6.2f}s  占 {other / chat_total * 100:>4.1f}%"
                "（网络、序列化、SSE 推送等）"
            )

    # 工具
    tools = [r for r in records if r.get("event") == "tool.call"]
    if tools:
        print("\n=== 工具调用 ===")
        print(f"总次数：{len(tools)}")
        by_tool: dict[str, list[int]] = {}
        fails = Counter()
        for r in tools:
            by_tool.setdefault(r.get("tool", "?"), []).append(int(r.get("elapsed_ms") or 0))
            if not r.get("ok", True):
                fails[r.get("tool", "?")] += 1
        for name, ms in sorted(by_tool.items(), key=lambda kv: -len(kv[1])):
            extra = f"  失败 {fails[name]} 次" if fails[name] else ""
            print(f"  {name:<18} {len(ms):>4} 次   平均 {mean(ms):>5.0f}ms{extra}")

    # 其余事件
    others = {k: v for k, v in events.items() if k not in
              {"request.start", "request.header", "chat.start", "chat.end",
               "llm.call", "tool.call", "chat.error", "request.error"}}
    if others:
        print("\n=== 其他事件 ===")
        for name, count in others.items():
            print(f"  {name:<18} {count} 次")


if __name__ == "__main__":
    main()
