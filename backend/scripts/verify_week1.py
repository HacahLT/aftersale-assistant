"""Week-1 offline verification with a mocked DeepSeek client."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.models.schemas import ChatMessage  # noqa: E402
from app.services.agent import stream_chat  # noqa: E402


class FakeDelta:
    def __init__(
        self,
        content: str | None = None,
        tool_calls: list[Any] | None = None,
        role: str | None = None,
    ):
        self.content = content
        self.tool_calls = tool_calls
        self.role = role


class FakeChoice:
    def __init__(self, delta: FakeDelta):
        self.delta = delta


class FakeChunk:
    def __init__(self, delta: FakeDelta):
        self.choices = [FakeChoice(delta)]


class FakeStream:
    def __init__(self, chunks: list[FakeChunk]):
        self._chunks = chunks

    def __aiter__(self):
        self._iter = iter(self._chunks)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class FakeCompletions:
    def __init__(self):
        self.calls = 0

    async def create(self, **kwargs: Any):
        self.calls += 1
        if self.calls == 1:
            tool_call = SimpleNamespace(
                index=0,
                id="call_1",
                function=SimpleNamespace(
                    name="get_ticket",
                    arguments='{"ticket_id":"T-1001"}',
                ),
            )
            return FakeStream(
                [
                    FakeChunk(FakeDelta(role="assistant")),
                    FakeChunk(FakeDelta(tool_calls=[tool_call])),
                ]
            )
        return FakeStream(
            [
                FakeChunk(FakeDelta(content="工单 T-1001 当前状态：处理中，处理人：张师傅。")),
            ]
        )


class FakeChat:
    def __init__(self):
        self.completions = FakeCompletions()


class FakeClient:
    def __init__(self):
        self.chat = FakeChat()


async def main() -> None:
    # 第 4 周起 get_ticket 改读 PostgreSQL；本脚本定位是「离线验证 Agent 工具循环」，
    # 所以这里把仓储层替换成 mock，避免依赖数据库与 SSH 隧道。
    import app.db.tickets_repo as tickets_repo

    sample = {
        item["id"].upper(): item
        for item in json.loads(
            (ROOT / "data" / "tickets.json").read_text(encoding="utf-8")
        )
    }

    async def fake_get_ticket(ticket_id: str):
        return sample.get(ticket_id.strip().upper())

    tickets_repo.get_ticket = fake_get_ticket  # type: ignore[assignment]

    client = FakeClient()
    events: list[tuple[str, dict]] = []
    async for raw in stream_chat(
        [ChatMessage(role="user", content="查一下工单 T-1001")],
        client=client,  # type: ignore[arg-type]
    ):
        event = "message"
        data_line = ""
        for line in raw.strip().split("\n"):
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        events.append((event, json.loads(data_line)))

    names = [e for e, _ in events]
    assert "tool_call" in names, events
    assert "tool_result" in names, events
    assert "token" in names, events
    assert "done" in names, events

    tool_result = next(d for e, d in events if e == "tool_result")
    assert tool_result["result"]["found"] is True
    assert tool_result["result"]["ticket"]["id"] == "T-1001"
    assert tool_result["result"]["ticket"]["status"] == "处理中"

    tokens = "".join(d["content"] for e, d in events if e == "token")
    assert "处理中" in tokens
    print("WEEK1_VERIFY_OK")
    print(tokens)


if __name__ == "__main__":
    asyncio.run(main())
