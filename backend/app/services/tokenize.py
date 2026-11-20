"""中文分词：为全文检索（tsvector）准备词项。

设计要点：
- Postgres 自带 `simple` 配置不切中文，因此由应用层 jieba 分词后写入 `tsv`。
- 故障码/型号（E3、F1、T-1001）先用正则整体提取，避免被 jieba 切碎。
- jieba 未安装时降级：返回空列表（关键词路跳过，仍走向量路），不阻塞主链路。
"""
from __future__ import annotations

import re

# 领域词：不加进 jieba 词表会被切碎，影响召回
DOMAIN_WORDS: tuple[str, ...] = (
    "保修",
    "延保",
    "退换货",
    "退货",
    "换货",
    "三包",
    "压缩机",
    "主板",
    "滤网",
    "遥控器",
    "内机",
    "外机",
    "铜管",
    "制冷",
    "制热",
    "不制冷",
    "不制热",
    "漏水",
    "异响",
    "故障码",
    "上门费",
    "人工费",
    "配件费",
    "发票",
    "以旧换新",
    "售后服务",
    "服务网点",
)

# 疑问词/虚词：作为检索词毫无区分度，反而会把无关片段召回
STOPWORDS: frozenset[str] = frozenset(
    {
        "的",
        "了",
        "是",
        "在",
        "有",
        "和",
        "与",
        "及",
        "对",
        "我",
        "你",
        "他",
        "它",
        "吗",
        "呢",
        "啊",
        "吧",
        "什么",
        "怎么",
        "怎样",
        "如何",
        "多少",
        "多久",
        "可否",
        "能否",
        "请问",
        "一下",
        "这个",
        "那个",
        "你们",
        "我们",
        "可以",
        "需要",
        "问题",
        "情况",
    }
)

# 故障码/型号：字母数字组合（E3、F1、T-1001）
_CODE_PATTERN = re.compile(r"[A-Za-z]+[-]?\d+|\d+[-]?[A-Za-z]+")
# tsquery 里这些字符有语法含义，必须清洗掉（含 `-`，否则 to_tsquery 可能语法报错）
_TSQUERY_UNSAFE = re.compile(r"[&|!():*'\\<>-]")

_jieba = None
_jieba_checked = False


def _get_jieba():
    """惰性加载 jieba 并注册领域词；不可用时返回 None（关键词路降级）。"""
    global _jieba, _jieba_checked
    if not _jieba_checked:
        try:
            import jieba  # noqa: PLC0415 - 惰性导入，未安装时不阻塞向量检索

            for word in DOMAIN_WORDS:
                jieba.add_word(word)
            _jieba = jieba
        except ImportError:
            _jieba = None
        _jieba_checked = True
    return _jieba


def _is_meaningful(token: str) -> bool:
    token = token.strip()
    if not token:
        return False
    if token in STOPWORDS:
        return False
    # 单个汉字没有区分度；单个字母/数字也跳过
    if len(token) == 1 and not token.isascii():
        return False
    return True


def is_available() -> bool:
    """jieba 是否可用（不可用时关键词检索降级为纯向量检索）。"""
    return _get_jieba() is not None


def tokenize(text: str) -> list[str]:
    """把文本切成用于检索的词项列表。

    降级约定：jieba 不可用时**只返回正则提取的故障码/型号**，中文不产生词项。
    这样索引侧（tsv）与查询侧口径一致，不会出现「索引用 2-gram、查询用 jieba」的错配。
    """
    text = (text or "").strip()
    if not text:
        return []

    tokens: list[str] = []

    # 1) 先把故障码/型号整体摘出来（不依赖 jieba）
    codes = _CODE_PATTERN.findall(text)
    tokens.extend(c.strip() for c in codes)
    rest = _CODE_PATTERN.sub(" ", text)

    # 2) 其余文本交给 jieba
    jieba = _get_jieba()
    if jieba is not None:
        words = list(jieba.cut(rest))
        tokens.extend(w.strip() for w in words if _is_meaningful(w))

    # 3) 去重（保留首次出现的顺序）
    return list(dict.fromkeys(tokens))


def to_tsquery_string(tokens: list[str]) -> str:
    """把词项拼成 OR 语义的 tsquery 字符串；无有效词项时返回空串。"""
    safe = [_TSQUERY_UNSAFE.sub("", t).strip() for t in tokens]
    safe = [s for s in safe if s]
    return " | ".join(safe)


def to_tsvector_text(text: str) -> str:
    """把文本转成写入 `to_tsvector('simple', ...)` 的空格分隔词串。"""
    tokens = tokenize(text)
    safe = [_TSQUERY_UNSAFE.sub("", t).strip() for t in tokens]
    return " ".join(s for s in safe if s)
