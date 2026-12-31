"""Fails when a change makes search worse.

The Bitext half was not used while tuning. The handwritten questions were seen, so they prove less.
"""

from dataclasses import asdict

import pytest
from database import Database
from evaluate import bitext, handwritten, score
from rag.database import Caller, acting_for
from rag.search import Search


@pytest.mark.parametrize(
    ("questions", "least"),
    [
        (bitext(40, held_out=True), {"hit_1": 0.58, "hit_5": 0.87, "mrr": 0.69}),
        (handwritten(), {"hit_1": 0.72, "hit_5": 0.94, "mrr": 0.83}),
    ],
    ids=["Bitext, held out", "handwritten"],
)
def test_search_finds_the_right_section(database: Database, search: Search, questions: list, least: dict[str, float]):
    with database.session("agents") as connection, acting_for(connection, Caller("u1", "customer", 1)) as cursor:
        scores, by_intent = score(questions, lambda question: [passage.id for passage in search.find(cursor, question)])
    print(scores, sorted(by_intent.items(), key=lambda item: item[1])[:8])
    assert {name: value for name, value in asdict(scores).items() if value < least.get(name, 0)} == {}
