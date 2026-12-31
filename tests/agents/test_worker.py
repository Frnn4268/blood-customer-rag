"""The queue, from a stored question to a stored answer, on a real database."""

import os
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator
from decimal import Decimal

import httpx2
import psycopg
import pytest
from claude_double import FakeClaude, cited
from conftest import FakeSearch, replies
from containers import eventually
from database import Database, load_seed, running_database
from rag.answering import Outcome
from rag.privacy import mask
from rag.worker import Worker, claim, finish


@pytest.fixture(scope="module")
def database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Database]:
    with running_database(f"worker-test-{uuid.uuid4().hex[:8]}", tmp_path_factory.mktemp("secrets")) as started:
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

    def worker(self, fake: FakeClaude, **options: object) -> Worker:
        return Worker(self.connect, fake.sdk(), FakeSearch(), **options)


@pytest.fixture
def queue(database: Database) -> Iterator[Queue]:
    yield Queue(database)
    database.admin("TRUNCATE chat.questions, chat.model_calls, chat.workers")


def test_a_question_is_answered_and_its_cost_is_stored(queue: Queue):
    question, fake = queue.ask(), FakeClaude(replies())
    with queue.connect() as connection:
        assert queue.worker(fake).step(connection)
        assert not queue.worker(fake).step(connection)
    state, answer, citations, _, attempts = queue.read(question)
    assert (state, answer, attempts) == ("answered", "You can return most items within 30 days.[1]", 1)
    assert citations == [
        {
            "source": "policy:refunds#refund-policy",
            "title": "Returns and refunds: Refund policy",
            "quote": "You can return most items within 30 days of delivery.",
        }
    ]
    with queue.database.session("migrator") as connection:
        # The owner of the table does not see the rows either.
        assert connection.execute("SELECT count(*) FROM chat.model_calls").fetchone()[0] == 0
    with queue.connect() as connection:
        assert connection.execute("SELECT count(*), sum(cost_usd) FROM chat.model_calls").fetchone() == (
            6,
            Decimal("0.015300"),
        )


def test_an_unreachable_claude_is_a_failure_and_not_an_answer(queue: Queue):
    question, fake = queue.ask(), FakeClaude(replies())
    fake.on_request = lambda *_: httpx2.Response(529, headers={"retry-after": "0"})
    with queue.connect() as connection:
        queue.worker(fake).step(connection)
    assert queue.read(question)[:4] == ("failed", None, [], "router: OverloadedError")


def test_two_workers_never_take_the_same_question(queue: Queue):
    ids = {queue.ask() for _ in range(6)}
    with queue.connect() as one, queue.connect() as two, one.transaction(), two.transaction():
        taken = [claim(connection).id for connection in (one, two) * 3]
    assert sorted(taken) == sorted(ids)


def test_a_question_of_a_worker_that_disappeared_is_taken_again_but_not_forever(queue: Queue):
    question, fake = queue.ask(), FakeClaude(replies())
    with queue.connect() as connection:
        lost = claim(connection)
        assert claim(connection) is None, "the first worker still has time"
        for _ in range(2):
            connection.execute("UPDATE chat.questions SET lease_until = now() - interval '1 second'")
            newest = claim(connection)
        assert newest.attempts == 3
        assert not finish(connection, lost, "failed", Outcome("abstained"), []), "the first worker came back too late"
        connection.execute("UPDATE chat.questions SET lease_until = now() - interval '1 second'")
        queue.worker(fake).step(connection)
    assert queue.read(question)[0] == "failed"
    assert not fake.requests


@pytest.mark.parametrize(
    "caller", [{"subject": "u1", "role": "customer", "customer_id": 1}, {"subject": "agent-1", "role": "support"}]
)
def test_orders_are_read_as_the_person_who_asked(queue: Queue, caller: dict):
    queue.ask("What did I order?", 1, **caller)
    route = {"topic": "orders", "searches": [], "orders": []}
    fake = FakeClaude(replies(router=[route], writer=[cited("Here it is.")]))
    with queue.connect() as connection:
        queue.worker(fake).step(connection)
    assert "Order O1 was placed" in str(fake.sent_to("writer"))


def test_support_that_lost_the_customer_gets_nothing(queue: Queue):
    queue.ask("What did they order?", 1, subject="agent-1", role="support")
    fake = FakeClaude(replies(router=[{"topic": "orders", "searches": [], "orders": []}]))
    queue.database.admin("DELETE FROM app.support_assignments WHERE support_subject = 'agent-1' AND customer_id = 1")
    try:
        with queue.connect() as connection:
            queue.worker(fake).step(connection)
        assert len(fake.requests) == 1, "the router ran, and then there was nothing to answer from"
    finally:
        queue.database.admin("INSERT INTO app.support_assignments VALUES ('agent-1', 1)")


def test_the_worker_runs_until_it_is_stopped(queue: Queue):
    questions, fake = [queue.ask() for _ in range(3)], FakeClaude(replies())
    worker = queue.worker(fake)
    thread = threading.Thread(target=worker.run)
    thread.start()
    try:
        eventually(lambda: all(queue.read(question)[0] == "answered" for question in questions), seconds=20)
        with queue.database.session("api") as connection:
            seen = connection.execute("SELECT max(seen_at) > now() - interval '30 seconds' FROM chat.workers")
            assert seen.fetchone()[0]
    finally:
        worker.stopping.set()
        thread.join(10)
    assert not thread.is_alive()


@pytest.mark.parametrize("problem", ["wrong key", "no money"])
def test_a_worker_that_cannot_answer_does_not_report_for_work(queue: Queue, problem: str):
    fake = FakeClaude(replies())
    fake.models_status = 401 if problem == "wrong key" else 200
    with queue.connect() as connection:
        if problem == "no money":
            connection.execute(
                "INSERT INTO chat.model_calls (agent, model, input_tokens, output_tokens, cache_read_tokens,"
                " cache_write_tokens, cost_usd, milliseconds, outcome) VALUES ('t', 't', 0, 0, 0, 0, 5, 0, 't')"
            )
        worker = queue.worker(fake)
        worker.report(connection)
        assert not worker.ready.is_set()
        assert not connection.execute("SELECT count(*) FROM chat.workers").fetchone()[0]


def test_a_worker_that_is_not_ready_leaves_questions_alone(queue: Queue):
    question, fake = queue.ask(), FakeClaude(replies())
    fake.models_status = 401
    worker = queue.worker(fake)
    thread = threading.Thread(target=worker.run)
    thread.start()
    worker.stopping.wait(2)
    worker.stopping.set()
    thread.join(10)
    assert queue.read(question)[0] == "queued"


def test_every_answer_is_in_the_audit_log(queue: Queue):
    question = queue.ask()
    with queue.connect() as connection:
        queue.worker(FakeClaude(replies())).step(connection)
    with queue.database.session("api", subject="x", role="auditor") as connection:
        events = connection.execute(
            "SELECT db_user, subject, role, resource FROM audit.events WHERE action = 'question.answer'"
        ).fetchall()
    assert queue.read(question)[0] == "answered"
    assert ("agents", "u1", "customer", "customer:1") in events


def test_logs_hold_no_text_from_the_customer(queue: Queue, capsys: pytest.CaptureFixture[str]):
    queue.ask("My secret is swordfish")
    reject = {"reason": "The swordfish is secret.", "approved": False}
    with queue.connect() as connection:
        queue.worker(FakeClaude(replies(judge_safe=[reject]))).step(connection)
    logged = capsys.readouterr().out
    assert '"reason": "rejected"' in logged
    assert "swordfish" not in logged


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Write to ana.uno+x@mail.example.com now", "Write to [email] now"),
        ("Card 4111 1111 1111 1111, please", "Card [number], please"),
        ("Call +502 5555-1234", "Call [number]"),
        ("Call (502) 5555 1234.", "Call ([number]."),
        ("Orders 537626 537627 and C537628", "Orders 537626 537627 and C537628"),
        ("Bought on 2010-12-01 for £1,200.00", "Bought on 2010-12-01 for £1,200.00"),
    ],
)
def test_personal_data_is_masked_before_claude_sees_it(text: str, masked: str):
    assert mask(text) == masked


def test_masking_happens_before_the_first_call(queue: Queue):
    queue.ask("I am ana@example.com, card 4111111111111111")
    fake = FakeClaude(replies())
    with queue.connect() as connection:
        queue.worker(fake).step(connection)
    assert fake.requests
    assert "ana@example.com" not in str(fake.requests)
    assert "4111111111111111" not in str(fake.requests)


def test_langsmith_stays_off_even_if_the_environment_turns_it_on():
    script = "import rag, langsmith.utils as u; print(u.tracing_is_enabled())"
    on = os.environ | {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true", "LANGSMITH_API_KEY": "x"}
    result = subprocess.run([sys.executable, "-c", script], env=on, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "False"
