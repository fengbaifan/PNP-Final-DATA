"""名称归一与专有名词判断：程序自动合并实体时，用来比较两个名称是不是同一个，以及判断名称里有没有专有名词。

设计说明的口径是：去掉敬称、冠词与所有格之后名称完全相同、并且名称里至少有一个专有名词，才算「同名」；
纯称谓或类名（the King、the Pope、a cardinal）即使写法相同也不算，因为它们在不同地方多半指不同的对象。
「Florentine sculptor」「His Holiness」这类描述也不是名称：民族与城市的形容词、敬称、物主代词都不算专有名词。
"""
from __future__ import annotations

import re
import unicodedata

#: 称谓与头衔：不算专有名词；出现在名称开头时也当作敬称去掉。
TITLE_WORDS: frozenset[str] = frozenset(
    "king queen pope emperor empress duke duchess grand prince princess cardinal lord lady don donna sir "
    "count countess marquis marchese marquess abate padre fra signor signora monsignor saint president doge "
    "viceroy bishop archbishop monsieur madame mademoiselle contessa baron baronet chevalier cavaliere reverend "
    "messer madonna holiness majesty highness excellency eminence grace".split()
)

#: 民族与城市的形容词：大写，但只是修饰语，不算专有名词。
DEMONYMS: frozenset[str] = frozenset(
    "florentine roman venetian bolognese neapolitan genoese sicilian tuscan lombard milanese italian french "
    "flemish spanish english dutch british german european austrian portuguese greek turkish swiss polish danish".split()
)

_ARTICLES = frozenset({"the", "a", "an"})
_POSSESSIVES = frozenset({"his", "her", "its", "their"})
_LEADING_TITLE_RE = re.compile(
    r"^(?:" + "|".join(sorted(_ARTICLES | _POSSESSIVES | TITLE_WORDS | {"st"}, key=len, reverse=True)) + r")\s+",
    re.IGNORECASE,
)
_POSSESSIVE_RE = re.compile(r"['’]s$")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z]")
_TOKEN_RE = re.compile(r"[^\W_]+")


def normalize_text(s) -> str:
    """NFKC 归一、转小写、连续空白折成一个空格。"""
    return " ".join(unicodedata.normalize("NFKC", str(s or "")).casefold().split())


def core_name(s) -> str:
    """去掉所有格与开头的冠词、物主代词、称谓之后的名称；只剩称谓时就是那个称谓本身（如 the King → king）。"""
    s = _POSSESSIVE_RE.sub("", normalize_text(s)).strip()
    previous = None
    while s and s != previous:
        previous = s
        s = _LEADING_TITLE_RE.sub("", s).strip()
    return s


def name_tokens(s) -> tuple[str, ...]:
    """`core_name` 里的一个个词（字母数字串），供比较名称之间的包含关系或同姓。"""
    return tuple(_TOKEN_RE.findall(core_name(s)))


def has_proper_noun(text: str, starts_sentence: bool) -> bool:
    """名称里有没有专有名词：大写、且不是称谓、民族或城市形容词、冠词、物主代词的词算；
    提及在句首且不止一个词时，第一个词不算。"""
    tokens = text.split()
    proper = [
        w for w in tokens
        if w[:1].isupper()
        and _NON_ALNUM_RE.sub("", w).lower() not in TITLE_WORDS | DEMONYMS
        and w.lower() not in _ARTICLES | _POSSESSIVES
    ]
    if starts_sentence and len(tokens) > 1 and tokens[0] in proper:
        proper.remove(tokens[0])
    return bool(proper)
