import uuid
from collections.abc import Callable, Iterator
from contextlib import nullcontext

import psycopg
import pytest
from claude_double import APPROVE, FakeClaude, cited
from database import Database, load_seed, running_database
from rag.answering import Outcome, Question, Team
from rag.claude import Budget
from rag.search import Passage
from rag.worker import Worker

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
        team = Team(fake.client(budget), search or FakeSearch(), None, lambda: nullcontext(None), jury=jury)
        return team.answer(Question(question, 1)), fake

    return run


@pytest.fixture(scope="session")
def database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Database]:
    with running_database(f"agents-test-{uuid.uuid4().hex[:8]}", tmp_path_factory.mktemp("secrets")) as started:
        load_seed(started)
        yield started


class Queue:
    def __init__(self, database: Database):
        self.database = database

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1", port=self.database.port, dbname="app", user="agents",
            password=self.database.passwords["agents"], autocommit=True,
        )  # fmt: skip

    def ask(self, text: str = "How long do I have?", customer: int = 1, **context: object) -> str:
        """Stores a question exactly as the API does."""
        caller = context or {"subject": "u1", "role": "customer", "customer_id": customer}
        with self.database.session("api", **caller) as connection:
            stored = connection.execute(
                "INSERT INTO chat.questions (customer_id, question) VALUES (%s, %s) RETURNING id::text",
                (customer, text),
            ).fetchone()[0]
            connection.commit()
        return stored

    def read(self, question: str, columns: str = "state, answer, citations, reason, attempts") -> tuple:
        with self.database.session("agents", subject="u1", role="customer") as connection:
            return connection.execute(f"SELECT {columns} FROM chat.questions WHERE id = %s", (question,)).fetchone()

    def worker(self, fake: FakeClaude, products: object = None, **options: object) -> Worker:
        return Worker(self.connect, fake.sdk(), FakeSearch(), products, **options)


@pytest.fixture
def queue(database: Database) -> Iterator[Queue]:
    yield Queue(database)
    database.admin("TRUNCATE chat.requests, chat.questions, chat.model_calls, chat.workers")
