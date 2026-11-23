"""Markdown 分块：按标题分节，再按句子边界切窗口，块内容带标题前缀以便检索。"""
from __future__ import annotations

import re

# 在句末标点之后切分，保留标点本身
_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？!?；;])")

# 尾块短于该长度时并入前一块，避免产生「只有一两句」的碎片块
_MIN_TAIL_CHARS = 40

# 正文短于该长度的块，与相邻块合并（短块 embedding 信息量低，且易被无关查询命中）
_MIN_CHUNK_BODY = 40
# 合并后总长上限，避免把整篇短文塞成一个大块
_MAX_MERGED_CHARS = 800


def _body_len(chunk: str) -> int:
    """块正文长度（去掉开头的【标题】行）。"""
    lines = chunk.splitlines()
    if lines and lines[0].startswith("【"):
        return len("\n".join(lines[1:]).strip())
    return len(chunk.strip())


def _split_by_headings(text: str) -> list[tuple[str, str]]:
    """按 Markdown 标题行（#/##/###）分节，返回 [(标题路径, 正文)]。

    块级引用行（`>` 开头）在语料里是文档元数据（`> 类型：故障`）。
    这类行**不单独成块**——否则会生成「【空调常见故障代码】> 类型：故障」这种
    空壳块，向量检索偶尔命中，关键词检索则会因「故障」一词系统性召回它。
    处理方式：挂起元数据，并入紧随其后的第一个有正文的小节开头。
    """
    blocks: list[tuple[str, str]] = []
    headings: list[str] = []
    body: list[str] = []
    pending_meta: list[str] = []

    def flush() -> None:
        nonlocal body, pending_meta
        content = "\n".join(body).strip()
        body = []
        if not content:
            # 本小节只有标题没有正文：元数据继续挂起，等下一个有正文的小节
            return
        if pending_meta:
            meta = "\n".join(pending_meta).strip()
            pending_meta = []
            content = f"{meta}\n\n{content}"
        blocks.append((" > ".join(headings), content))

    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("#"):
            flush()
            level = len(s) - len(s.lstrip("#"))
            title = s[level:].strip()
            # level 1 重置标题栈，其余按层级替换
            headings = headings[: max(0, level - 1)]
            headings.append(title)
        elif s.startswith(">"):
            pending_meta.append(s)
        else:
            body.append(raw)
    flush()

    # 极端情况：文档只有元数据、没有任何正文，避免内容丢失
    if not blocks and pending_meta:
        blocks.append((" > ".join(headings), "\n".join(pending_meta).strip()))
    return blocks


def _split_window(text: str, size: int, overlap: int) -> list[str]:
    """把长文本按句子边界切成 ~size 字符的窗口，相邻窗口重叠 overlap 字符。"""
    text = text.strip()
    if len(text) <= size:
        return [text]

    units = [u.strip() for u in _SENTENCE_BOUNDARY.split(text) if u.strip()]
    if not units:
        return [text[:size]]

    chunks: list[str] = []
    cur = ""
    for u in units:
        if cur and len(cur) + len(u) > size:
            chunks.append(cur.strip())
            keep = cur[-overlap:] if overlap > 0 else ""
            cur = keep + u
        else:
            cur += u
    if cur.strip():
        chunks.append(cur.strip())

    # 尾块过短：多是上一窗口的重叠残留，并入前一块避免碎片
    if len(chunks) >= 2 and len(chunks[-1]) < _MIN_TAIL_CHARS:
        chunks[-2] = f"{chunks[-2]}\n{chunks[-1]}"
        chunks.pop()
    return chunks


def chunk_markdown(
    text: str,
    *,
    title: str = "",
    chunk_size: int = 400,
    chunk_overlap: int = 60,
) -> list[str]:
    """把一篇 Markdown 切成带标题前缀的文本块。

    每块形如「【保修政策 > 保修期限】整机自购买之日起保修 2 年……」，
    标题前缀能在检索阶段提供“这段在讲什么”的语义上下文。
    """
    result: list[str] = []
    for path, body in _split_by_headings(text):
        path_parts = path.split(" > ") if path else []
        all_parts = ([title] if title else []) + path_parts
        # 正文首标题若与文件名标题重复，去掉一个，避免「保修政策 > 保修政策」这种重复
        if len(all_parts) >= 2 and all_parts[0] == all_parts[1]:
            all_parts = all_parts[1:]
        prefix = " > ".join(all_parts)
        header = f"【{prefix}】\n" if prefix else ""

        for piece in _split_window(body, chunk_size, chunk_overlap):
            result.append((header + piece).strip())

    # 兜底：无任何标题或正文极端情况，直接按窗口切全文
    if not result and text.strip():
        for piece in _split_window(text, chunk_size, chunk_overlap):
            result.append(piece.strip())

    result = [c for c in result if c]

    # 短块合并：正文过短的块并入相邻块（各自保留自己的【标题】行，语义不丢）
    merged: list[str] = []
    for chunk in result:
        too_short = _body_len(chunk) < _MIN_CHUNK_BODY
        prev_short = bool(merged) and _body_len(merged[-1]) < _MIN_CHUNK_BODY
        can_merge = (
            merged
            and (too_short or prev_short)
            and len(merged[-1]) + len(chunk) <= _MAX_MERGED_CHARS
        )
        if can_merge:
            merged[-1] = f"{merged[-1]}\n\n{chunk}"
        else:
            merged.append(chunk)
    return merged
