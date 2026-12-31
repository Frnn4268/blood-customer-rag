from collections.abc import Callable
from contextlib import nullcontext

import pytest
from claude_double import APPROVE, FakeClaude, cited
from rag.answering import Outcome, Question, Team
from rag.claude import Budget
from rag.search import Passage

REFUNDS = Passage(
    "refunds#refund-policy", "Returns and refunds: Refund policy",
    "You can return most items within 30 days of delivery. Items must be unused.", 0.8,
)  # fmt: skip


class FakeSearch:
    """Returns the prepared passages for a search, and nothing for any other."""

    def __init__(self, passages: dict[str, list[Passage]] | None = None):
        self.passages = passages
        self.asked: list[str] = []

    def find(self, cursor: object, question: str, limit: int = 5) -> list[Passage]:  # noqa: ARG002
        self.asked.append(question)
        return [REFUNDS] if self.passages is None else self.passages.get(question, [])


def replies(**changes: list) -> dict[str, list]:
    """A conversation in which everything goes well, with some replies changed."""
    usual = {
        "router": [{"topic": "policy", "searches": ["refund policy"], "orders": []}],
        "grader": [{"sufficient": True, "searches": []}],
        "writer": [cited("You can return most items within 30 days.")],
        "judge_faithful": [APPROVE], "judge_useful": [APPROVE], "judge_safe": [APPROVE],
    }  # fmt: skip
    return {name.replace("_", "-"): value for name, value in (usual | changes).items()}


@pytest.fixture
def ask() -> Callable[..., tuple[Outcome, FakeClaude]]:
    def run(
        question: str = "How long do I have?", search: FakeSearch | None = None, budget: Budget | None = None,
        jury: str = "always", **changes: list,
    ) -> tuple[Outcome, FakeClaude]:  # fmt: skip
        fake = FakeClaude(replies(**changes))
        team = Team(fake.client(budget), search or FakeSearch(), lambda: nullcontext(None), jury=jury)
        return team.answer(Question(question, 1)), fake

    return run
