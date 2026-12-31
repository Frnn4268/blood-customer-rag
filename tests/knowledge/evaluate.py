"""Measures how often search finds the right section.

The questions come from the Bitext dataset, so nobody wrote them with these
documents in mind. Half of them are for tuning, and the tests use only the other half.
"""

import csv
import hashlib
import json
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[2]
ASSETS = ROOT / ".local" / "assets"


@dataclass(frozen=True)
class Question:
    text: str
    sections: frozenset[str]
    intent: str


def bitext(per_intent: int, *, held_out: bool) -> list[Question]:
    """A fixed sample. The hash of the text decides its half, so no question can change sides."""
    sections = json.loads((ROOT / "data" / "evaluation" / "intents.json").read_text())
    by_intent: dict[str, dict[str, str]] = {intent: {} for intent in sections}
    with (ASSETS / "questions.csv").open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            text = re.sub(r"\{\{[^}]*\}\}", "536365", row["instruction"]).strip()
            by_intent[row["intent"]][hashlib.sha256(text.lower().encode()).hexdigest()] = text
    return [
        Question(texts[key], frozenset(sections[intent]), intent)
        for intent, texts in by_intent.items()
        for key in sorted(k for k in texts if (int(k[-1], 16) % 2 == 1) == held_out)[:per_intent]
    ]


def handwritten() -> list[Question]:
    lines = (ROOT / "data" / "evaluation" / "questions.jsonl").read_text().splitlines()
    return [Question(r["question"], frozenset([r["section"]]), "handwritten") for r in map(json.loads, lines)]


@dataclass(frozen=True)
class Scores:
    questions: int
    hit_1: float
    hit_5: float
    mrr: float
    ndcg_5: float


def score(questions: Sequence[Question], find: Callable[[str], list[str]]) -> tuple[Scores, dict[str, float]]:
    """`find` returns section ids, best first. Also returns hit@5 for each intent."""
    hit_1 = hit_5 = mrr = ndcg = 0.0
    intents: dict[str, list[bool]] = {}
    for question in questions:
        found = find(question.text)[:5]
        places = [place for place, section in enumerate(found, 1) if section in question.sections]
        hit_1 += 1 in places
        hit_5 += bool(places)
        mrr += 1 / places[0] if places else 0
        ideal = sum(1 / math.log2(place + 1) for place in range(1, min(5, len(question.sections)) + 1))
        ndcg += sum(1 / math.log2(place + 1) for place in places) / ideal
        intents.setdefault(question.intent, []).append(bool(places))
    n = len(questions)
    by_intent = {intent: sum(hits) / len(hits) for intent, hits in intents.items()}
    return Scores(n, hit_1 / n, hit_5 / n, mrr / n, ndcg / n), by_intent
