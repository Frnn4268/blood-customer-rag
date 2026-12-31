"""Takes questions from PostgreSQL, answers them, and stores the answer with its cost.

It opens no port. While it cannot answer, it stops reporting for work and the API refuses new questions.
"""

import json
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

import anthropic
import psycopg
from opentelemetry.trace import Span
from psycopg.types.json import Jsonb

from rag import graph, prompts, telemetry
from rag.answering import Finder, Outcome, Question, Related, Team
from rag.claude import JUDGE, ROUTER, WRITER, Budget, Call, Claude, Unavailable
from rag.database import Caller, acting_for, connect
from rag.graph import GraphUnavailable, Products
from rag.models import Embedder
from rag.privacy import mask
from rag.search import Search

MAX_ATTEMPTS = 2
# Longer than the time budget of one question, so a question is never answered twice at once.
LEASE = "4 minutes"


def log(level: str, message: str, **fields: object) -> None:
    """Never pass the text of a question or an answer."""
    print(json.dumps({"level": level, "msg": message, **fields}, default=str), flush=True)


@dataclass(frozen=True)
class Job:
    id: str
    subject: str
    role: str
    customer_id: int
    question: str
    trace_id: str | None
    attempts: int
    span_id: str | None = None
    waited: float = 0

    @property
    def caller(self) -> Caller:
        return Caller(self.subject, self.role, self.customer_id if self.role == "customer" else None)


def claim(connection: psycopg.Connection) -> Job | None:
    """Takes the oldest question, or one whose earlier worker disappeared."""
    row = connection.execute(
        "UPDATE chat.questions SET state = 'running', attempts = attempts + 1, lease_until = now() + %s::interval"
        " WHERE id = (SELECT id FROM chat.questions WHERE state = 'queued'"
        " OR (state = 'running' AND lease_until < now()) ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)"
        " RETURNING id::text, subject, role, customer_id, question, trace_id, attempts, span_id,"
        " extract(epoch FROM clock_timestamp() - created_at)::float",
        (LEASE,),
    ).fetchone()
    return Job(*row) if row else None


def earlier(cursor: psycopg.Cursor, job: Job) -> tuple[tuple[str, str], ...]:
    """The last questions of this person about this customer, oldest first. Older ones are a new conversation."""
    cursor.execute(
        "SELECT question, COALESCE(answer, 'No answer was found.') FROM chat.questions"
        " WHERE subject = %s AND role = %s AND customer_id = %s AND state IN ('answered', 'abstained')"
        " AND finished_at > now() - interval '30 minutes' ORDER BY created_at DESC LIMIT 3",
        (job.subject, job.role, job.customer_id),
    )
    return tuple((mask(asked), answer) for asked, answer in reversed(cursor.fetchall()))


def finish(connection: psycopg.Connection, job: Job, state: str, outcome: Outcome, calls: list[Call]) -> bool:
    """Stores the result and the cost together. Returns False if another worker has taken the question over."""
    with acting_for(connection, job.caller) as cursor:
        cursor.executemany(
            "INSERT INTO chat.model_calls (question_id, agent, model, input_tokens, output_tokens, cache_read_tokens,"
            " cache_write_tokens, cost_usd, milliseconds, outcome) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(job.id, *asdict(call).values()) for call in calls],
        )
        cursor.execute(
            "UPDATE chat.questions SET state = %s, answer = %s, citations = %s, reason = %s, prompt_version = %s,"
            " finished_at = clock_timestamp(), lease_until = NULL"
            " WHERE id = %s AND state = 'running' AND attempts = %s",
            (
                state, outcome.text or None, Jsonb([asdict(citation) for citation in outcome.citations]),
                outcome.reason or None, prompts.VERSION, job.id, job.attempts,
            ),
        )  # fmt: skip
        if cursor.rowcount != 1:
            return False
        for order in outcome.orders:
            cursor.execute(
                "INSERT INTO chat.requests (question_id, kind, order_id, customer_id) VALUES (%s, %s, %s, %s)"
                " ON CONFLICT DO NOTHING",
                (job.id, outcome.request, order, job.customer_id),
            )
        return True


class Worker:
    def __init__(
        self,
        connect: Callable[[], psycopg.Connection],
        client: anthropic.Anthropic,
        search: Finder,
        products: Related,
        *,
        daily_usd: Decimal = Decimal(5),
    ):
        self._connect = connect
        self._client = client
        self._search = search
        self._products = products
        self._daily_usd = daily_usd
        self._problem: str | None = None
        self._ask_claude_after = 0.0
        self.stopping = threading.Event()
        self.ready = threading.Event()

    # Reporting for work

    def check(self, connection: psycopg.Connection) -> str | None:
        """Why no question can be answered now, or None. Asking about a model is free."""
        today = "SELECT COALESCE(sum(cost_usd), 0) FROM chat.model_calls WHERE occurred_at >= date_trunc('day', now())"
        if connection.execute(today).fetchone()[0] >= self._daily_usd:
            return "the money for today is spent"
        if time.monotonic() < self._ask_claude_after:
            return self._problem
        self._ask_claude_after = time.monotonic() + 60
        try:
            for model in (WRITER, JUDGE, ROUTER):
                self._client.models.retrieve(model, timeout=10)
        except anthropic.APIError as error:
            return f"Claude is not available: {type(error).__name__}"
        return None

    def report(self, connection: psycopg.Connection) -> None:
        problem = self.check(connection)
        if problem != self._problem:
            log("error" if problem else "info", "changed", taking_questions=not problem, reason=problem)
        self._problem = problem
        if problem:
            self.ready.clear()
            return
        connection.execute(
            "INSERT INTO chat.workers VALUES ('agents', now()) ON CONFLICT (name) DO UPDATE SET seen_at = now()"
        )
        connection.execute("DELETE FROM chat.questions WHERE created_at < now() - interval '90 days'")
        self.ready.set()

    # Answering

    def step(self, connection: psycopg.Connection) -> bool:
        """Answers one question. Returns False if none was waiting."""
        job = claim(connection)
        if job is None:
            return False
        with telemetry.continuing(job.trace_id, job.span_id, "answer question") as span:
            self._finish(connection, job, span)
        return True

    def _finish(self, connection: psycopg.Connection, job: Job, span: Span) -> None:
        started = time.monotonic()
        calls: list[Call] = []
        state, outcome = "failed", Outcome("abstained", reason="gave up after repeated failures")
        if job.attempts <= MAX_ATTEMPTS:
            state, outcome = self._answer(connection, job, calls)
        stored = finish(connection, job, state, outcome, calls)
        # What follows the colon can quote the customer's data.
        reason = outcome.reason.split(":")[0]
        seconds = time.monotonic() - started
        telemetry.finished(span, state, reason, job.waited, seconds)
        log(
            "info", "question finished", question=job.id, trace_id=job.trace_id, role=job.role, state=state,
            reason=reason, stored=stored, attempts=job.attempts, calls=len(calls),
            cost_usd=sum((call.cost_usd for call in calls), Decimal(0)),
            milliseconds=round(seconds * 1000),
        )  # fmt: skip

    def _answer(self, connection: psycopg.Connection, job: Job, calls: list[Call]) -> tuple[str, Outcome]:
        def reading() -> AbstractContextManager[psycopg.Cursor]:
            return acting_for(connection, job.caller)

        try:
            with reading() as cursor:
                cursor.execute(
                    "INSERT INTO audit.events (action, resource, allowed, trace_id)"
                    " VALUES ('question.answer', %s, true, %s)",
                    (f"customer:{job.customer_id}", job.trace_id),
                )
                conversation = earlier(cursor, job)
            team = Team(Claude(self._client, Budget(), calls.append), self._search, self._products, reading)
            outcome = team.answer(Question(mask(job.question), job.customer_id, conversation))
        except (Unavailable, GraphUnavailable) as error:
            return "failed", Outcome("abstained", reason=str(error))
        return outcome.state, outcome

    # Running

    def _loop(self, work: Callable[[psycopg.Connection], bool], pause: float) -> None:
        """Repeats `work` with one connection, and opens a new one after a failure."""
        while not self.stopping.is_set():
            try:
                with self._connect() as connection:
                    connection.autocommit = True
                    while not self.stopping.is_set():
                        if not work(connection):
                            self.stopping.wait(pause)
            except Exception as error:
                # A bug or a lost database must not end the service. The text of the error can hold data.
                log("error", "work failed", kind=type(error).__name__)
                self.stopping.wait(1)

    def run(self, parallel: int = 2) -> None:
        def answer(connection: psycopg.Connection) -> bool:
            return self.ready.is_set() and self.step(connection)

        def report(connection: psycopg.Connection) -> bool:
            self.report(connection)
            return False

        threads = [threading.Thread(target=self._loop, args=(report, 10))]
        threads += [threading.Thread(target=self._loop, args=(answer, 0.5)) for _ in range(parallel)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()


def main() -> None:
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    key_file = Path(os.environ["ANTHROPIC_API_KEY_FILE"])
    # Without a key there is nothing to do, and nothing here pretends to be Claude.
    while not (key := key_file.read_text().strip() if key_file.exists() else ""):
        log("warning", "no Anthropic API key, so the API refuses questions")
        if stop.wait(60):
            return
    worker = Worker(
        connect,
        anthropic.Anthropic(api_key=key),
        Search(Embedder(Path(os.environ.get("ASSETS_DIR", "/assets")) / "models" / "embedder")),
        Products(graph.connect()),
        daily_usd=Decimal(os.environ.get("DAILY_BUDGET_USD", "5")),
    )
    worker.stopping = stop
    send_the_rest = telemetry.start(worker.ready.is_set)
    log("info", "started")
    worker.run(int(os.environ.get("PARALLEL_QUESTIONS", "2")))
    send_the_rest()
    log("info", "stopped")


if __name__ == "__main__":
    sys.exit(main())
