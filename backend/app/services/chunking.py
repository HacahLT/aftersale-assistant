"""Markdown 分块：按标题分节，再按句子边界切窗口，块内容带标题前缀以便检索。"""
from __future__ import annotations

import re

# 在句末标点之后切分，保留标点本身
_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？!?；;])")


def _split_by_headings(text: str) -> list[tuple[str, str]]:
    """按 Markdown 标题行（#/##/###）分节，返回 [(标题路径, 正文)]。"""
    blocks: list[tuple[str, str]] = []
    headings: list[str] = []
    body: list[str] = []

    def flush() -> None:
        nonlocal body
        content = "\n".join(body).strip()
        if content:
            blocks.append((" > ".join(headings), content))
        body = []

    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("#"):
            flush()
            level = len(s) - len(s.lstrip("#"))
            title = s[level:].strip()
            # level 1 重置标题栈，其余按层级替换
            headings = headings[: max(0, level - 1)]
            headings.append(title)
        else:
            body.append(raw)
    flush()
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

    return [c for c in result if c]
