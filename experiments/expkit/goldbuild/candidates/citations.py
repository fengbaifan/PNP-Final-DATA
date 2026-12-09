"""出处注的识别：页块末尾（或页与页之间）以注号开头的注释行里，哪些位置是交待文献出处的作者或书名。

出处注里陈述的史实照常算实体；只交待文献出处的部分（研究者的姓名、书名，后面跟着卷次、年份或页码）不是实体。
提示词已经这样要求，这里再认一遍，是为了在校验时点名：听不听这一条的模型，由校验兜住。
认法是保守的——只认「大写姓名，紧跟卷次、年份或页码」这一种写法，并且只在注释行的开头一段里找；
认不全的留给人工，认错的（把注释里的史实当成文献出处）由逐条被拒的记录兜底，不悄悄丢。
"""
from __future__ import annotations

import re

#: 注释行：行首是注号，后面紧跟大写字母或引号、括号
_NOTE_LINE_RE = re.compile(r"^[ \t]*\d{1,2}[ \t]+(?=[A-Z‘'(])", re.MULTILINE)
#: 文献出处里跟在作者或书名后面的部分：可选的卷次，然后是年份或页码（年份与页码的写法含常见 OCR 错字）
_TAIL_RE = re.compile(r"(?<!\w)(?:[IVXH]{1,4},\s*)?(?:(?:1[5-9]\d\d|i9\d\d|n\.\s?d\.)|pp?\.|passim|f{1,2}\.)")
#: 作者或书名：首字母大写的词，可带名的缩写，可由 and 或 e 连接两个词
_NAME_RE = re.compile(r"(?:[A-Z]\.\s*)?[A-Z][\w’'\-]+(?:\s+(?:and\s+|e\s+)?(?:[A-Z]\.\s*)?[A-Z][\w’'\-]+)*")
#: 只在注释行的开头这么多个字符里找：再往后多半是注释自己陈述的内容
NOTE_HEAD_CHARS = 160
#: 月份后面跟年份是日期（如 "6 July 1646"），不是文献出处
_MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august", "september",
           "october", "november", "december",
           "gennaio", "febbraio", "marzo", "maggio", "giugno", "luglio", "settembre", "ottobre", "novembre"}
#: 注释里「In 1646」「See Chapter 12」这类句子开头的词后面也会跟年份，不是姓名
_NOT_NAMES = {"in", "the", "and", "see", "of", "by", "for", "with", "before", "after", "about", "circa"}


def citation_authors(page_text: str) -> list[tuple[int, int]]:
    """页块正文里交待文献出处的作者或书名的字符区间，按出现先后。"""
    found: list[tuple[int, int]] = []
    for head in _NOTE_LINE_RE.finditer(page_text):
        line_end = page_text.find("\n", head.end())
        stop = len(page_text) if line_end < 0 else min(line_end, head.end() + NOTE_HEAD_CHARS)
        for tail in _TAIL_RE.finditer(page_text, head.end(), stop):
            end = tail.start()
            while end > head.end() and page_text[end - 1] in " \t,":
                end -= 1
            prefix = page_text[head.end():end].rstrip()
            # 紧挨着卷次、年份或页码之前的那个姓名
            names = [m for m in _NAME_RE.finditer(prefix) if m.end() == len(prefix)]
            if not names:
                continue
            first_word = re.split(r"[\s.]+", names[-1].group(0).strip(". "))[0].lower()
            if first_word in _MONTHS or first_word in _NOT_NAMES:
                continue
            found.append((head.end() + names[-1].start(), head.end() + names[-1].end()))
    return found


def names_citation(start: int, end: int, citations: list[tuple[int, int]]) -> bool:
    """一处提及是不是交待文献出处的作者或书名：它的结尾落在认出的姓名里面。

    提及可以比认出的姓名长出开头一段（姓名缩写、小写的姓，如 "G. A. Moschini" 对 "A. Moschini"），
    也可以只是其中的一部分（模型把 "Whinney and Millar" 拆成两处提法）。
    """
    return any(b_start < end <= b_end for b_start, b_end in citations)
