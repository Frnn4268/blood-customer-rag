"""Checks on an answer that need no model, so nothing in a prompt can talk them out of it."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from anthropic.types.beta import BetaMessage

from rag.evidence import Evidence

MAX_LENGTH = 4000


@dataclass(frozen=True)
class Citation:
    source: str
    title: str
    quote: str


@dataclass(frozen=True)
class Draft:
    # `[1]` in the text refers to the first citation.
    text: str
    citations: tuple[Citation, ...]
    # An answer with a problem is never shown. A doubt sends it to the jury.
    problems: tuple[str, ...]
    doubts: tuple[str, ...]


_FORBIDDEN = {
    "contains a link": r"https?:|www\.|\]\(|\b[a-z0-9-]+\.(com|net|org|io|example)\b",
    "contains an image or HTML": r"!\[|<[a-zA-Z/!]",
    "contains an email address": r"\b[\w.+-]+@[\w-]+\.\w+",
}


def _numbers(text: str) -> set[str]:
    """`£1,200.00`, `1200` and `1,200` are the same number."""
    found = re.findall(r"\d[\d,]*(?:\.\d+)?", text)
    return {re.sub(r"\.0+$", "", number.replace(",", "").rstrip(".")) for number in found}


def inspect(message: BetaMessage, evidence: Sequence[Evidence]) -> Draft:
    text, plain, citations, problems, doubts = "", "", [], [], []
    for block in message.content:
        if block.type != "text":
            continue
        marks = []
        quoted = ""
        for cited in block.citations or []:
            # The API builds these positions, but an answer is only as good as this link.
            index = getattr(cited, "search_result_index", -1)
            if cited.type != "search_result_location" or not 0 <= index < len(evidence):
                problems.append("cites something that was not provided")
                continue
            source = evidence[index]
            lines = source.lines[cited.start_block_index : cited.end_block_index]
            if not lines or cited.source != source.id:
                problems.append("cites something that was not provided")
                continue
            citation = Citation(source.id, source.title, " ".join(lines))
            if citation not in citations:
                citations.append(citation)
            marks.append(citations.index(citation) + 1)
            quoted += " " + citation.quote
        words = len(re.findall(r"\w+", block.text))
        if not marks and (words > 12 or _numbers(block.text)):
            doubts.append("a statement has no citation")
        elif marks and _numbers(block.text) - _numbers(quoted):
            doubts.append("a number is not in the cited text")
        plain += block.text
        text += block.text + "".join(f"[{mark}]" for mark in dict.fromkeys(marks))
    text = text.strip()
    if not citations:
        problems.append("has no citations")
    if not text or len(text) > MAX_LENGTH:
        problems.append("is empty or too long")
    problems += [label for label, pattern in _FORBIDDEN.items() if re.search(pattern, plain, re.IGNORECASE)]
    return Draft(text, tuple(citations), tuple(dict.fromkeys(problems)), tuple(dict.fromkeys(doubts)))
