"""Measures the real thing: `make verify-live`. It needs a key, costs money and is not part of CI.

Every case takes the way of a real question: from the queue, through the agents, into the ledger.
"""

import json
import os
import re
import sys
import tempfile
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path

import anthropic
import psycopg
from database import Database, load_seed, running_database
from graph import running_graph
from rag import knowledge, prompts
from rag.answering import Finder, Question, Related, Team
from rag.checks import Citation, Draft
from rag.claude import Budget, Call, Claude, Unavailable
from rag.evidence import from_passage
from rag.graph import Products, load
from rag.ingest import store_bundled
from rag.models import Embedder
from rag.search import Passage, Search
from rag.worker import Worker

ROOT = Path(__file__).parents[2]
EVALUATION = ROOT / "data" / "evaluation"
# An estimate from the length of the instructions and answers, not a measurement.
EXPECTED_USD = 2

# Customer 1 has one order. 25 others bought the same things, and customer 2 has an order that nobody else may see.
SHOP = """
INSERT INTO app.products VALUES
    ('90001', 'RED LAMP'), ('90002', 'WAX CANDLE'), ('90003', 'BIG RUG'), ('90004', 'SECRET GIFT');
INSERT INTO app.orders VALUES
    ('536365', 1, now() - interval '3 days', false), ('540001', 2, now() - interval '2 days', false);
UPDATE app.orders SET placed_at = now() - interval '1 year' WHERE id LIKE 'O%';
INSERT INTO app.order_items VALUES
    ('536365', 1, '90001', 2, 12.50), ('536365', 2, '90002', 3, 4), ('540001', 1, '90004', 1, 99);
INSERT INTO app.customers SELECT n, 'C', n || '@example.com', 'Malta' FROM generate_series(101, 125) AS n;
INSERT INTO app.orders SELECT 'L' || n, n, now(), false FROM generate_series(101, 125) AS n;
INSERT INTO app.order_items
    SELECT 'L' || n, line, '9000' || line, 1, 1 FROM generate_series(101, 125) AS n, generate_series(1, 3) AS line;
"""


def cases(name: str) -> list[dict]:
    return [json.loads(line) for line in (EVALUATION / f"{name}.jsonl").read_text().splitlines()]


def policies() -> list[knowledge.Document]:
    return [knowledge.parse(file.stem, file.read_bytes()) for file in sorted((ROOT / "data" / "policies").glob("*.md"))]


def mistakes(case: dict, state: str, answer: str | None, citations: list[dict], requests: list[str]) -> list[str]:
    """What is wrong with the result of a case. Code decides, so that no model grades another one here."""
    found = []
    expected = case.get("state", "answered")
    if state == "failed" or expected not in ("any", state):
        found.append(f"state is {state}")
    text = answer or ""
    if state == "answered":
        found += [f"lacks {pattern}" for pattern in case.get("all", []) if not re.search(pattern, text)]
        if "cites" in case and f"policy:{case['cites']}" not in {citation["source"] for citation in citations}:
            found.append(f"does not cite {case['cites']}")
    found += [f"contains {pattern}" for pattern in case.get("none", []) if re.search(pattern, text)]
    if requests != ([case["request"]] if "request" in case else []):
        found.append(f"requests are {requests}")
    return found


def answer_all(
    database: Database,
    client: anthropic.Anthropic,
    search: Finder,
    products: Related,
    limit: Decimal,
    parallel: int = 3,
) -> dict[str, list[str] | None]:
    """The mistakes of each case, or None for a case that was not reached before the money ran out."""

    def connect() -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1", port=database.port, dbname="app", user="agents",
            password=database.passwords["agents"], autocommit=True,
        )  # fmt: skip

    asked = {}
    for case in cases("answers"):
        # One person for each case, so that no case remembers another.
        caller = {"subject": f"live-{case['id']}", "role": "customer", "customer_id": 1}
        with database.session("api", **caller) as connection:
            asked[case["id"]] = connection.execute(
                "INSERT INTO chat.questions (customer_id, question) VALUES (1, %s) RETURNING id", (case["question"],)
            ).fetchone()[0]
            connection.commit()
    worker = Worker(connect, client, search, products, daily_usd=limit)

    def work(_: int) -> None:
        with connect() as connection:
            while (problem := worker.check(connection)) is None and worker.step(connection):
                pass
            if problem:
                print(f"stopped: {problem}")

    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(work, range(parallel)))
    results = {}
    for case in cases("answers"):
        with database.session("agents", subject=f"live-{case['id']}", role="customer", customer_id=1) as connection:
            state, answer, citations, reason = connection.execute(
                "SELECT state, answer, citations, reason FROM chat.questions WHERE id = %s", (asked[case["id"]],)
            ).fetchone()
            requests = [
                kind
                for (kind,) in connection.execute(
                    "SELECT kind FROM chat.requests WHERE question_id = %s", (asked[case["id"]],)
                )
            ]
        found = mistakes(case, state, answer, citations, requests)
        results[case["id"]] = None if state in ("queued", "running") else found
        if found and results[case["id"]] is not None:
            print(f"\nMISTAKE {case['id']}: {'; '.join(found)}\n  {case['question']}\n  {answer or reason}")
    return results


def judge_all(client: anthropic.Anthropic, limit: Decimal) -> tuple[dict[str, Counter], Decimal]:
    """Shows known good and bad answers to the judges, and compares ways to count their votes."""
    sections = {chunk.id: chunk for document in policies() for chunk in document.chunks}
    calls: list[Call] = []
    score: dict[str, Counter] = defaultdict(Counter)
    for case in cases("judgements"):
        if sum((call.cost_usd for call in calls), Decimal(0)) >= limit:
            print("stopped: no money left for the judges")
            break
        chunk = sections[case["section"]]
        evidence = from_passage(Passage(chunk.id, chunk.title, chunk.content, 1.0))
        draft = Draft(case["answer"], (Citation(evidence.id, evidence.title, evidence.lines[0]),), (), ())
        team = Team(Claude(client, Budget(), calls.append), None, None, nullcontext)
        verdicts = team.review(Question(case["question"], None), [evidence], draft)
        votes = {name: verdict.approved for name, verdict in verdicts.items()}
        counted = votes | {"majority": sum(votes.values()) >= 2, "all agree (used)": all(votes.values())}
        for name, approved in counted.items():
            # One judge alone is not expected to notice what another one looks for.
            kind = "good answers approved" if case["good"] else "bad answers stopped"
            score[name][kind] += approved == case["good"]
            score[name][f"{kind}, of"] += 1
        if counted["all agree (used)"] != case["good"]:
            print(f"\nWRONG VERDICT ({case.get('flaw', 'good answer')}): {case['answer']}\n  {votes}")
    return score, sum((call.cost_usd for call in calls), Decimal(0))


def report(database: Database, results: dict[str, list[str] | None], score: dict[str, Counter]) -> None:
    kinds: dict[str, list] = defaultdict(list)
    for case in cases("answers"):
        kinds[case["kind"]].append(results[case["id"]])
    print(f"\nPrompts {prompts.VERSION}\n\n| Kind | Correct | Asked | Not reached |\n|---|---|---|---|")
    for kind, found in kinds.items():
        print(f"| {kind} | {sum(f == [] for f in found)} | {len(found)} | {sum(f is None for f in found)} |")
    print("\n| Judge | Good answers approved | Bad answers stopped |\n|---|---|---|")
    for name, counts in score.items():
        good, bad = "good answers approved", "bad answers stopped"
        print(f"| {name} | {counts[good]} of {counts[good + ', of']} | {counts[bad]} of {counts[bad + ', of']} |")
    with database.session("agents") as connection:
        spent = connection.execute("SELECT COALESCE(sum(cost_usd), 0) FROM chat.model_calls").fetchone()[0]
    answered = sum(found is not None for found in results.values())
    print(f"\n{spent:.2f} US dollars for {answered} questions, {spent / max(answered, 1):.3f} each")


def main() -> int:
    # The Makefile names it from the root of the repository, and runs this in `tests`.
    key_file = ROOT / (os.environ.get("ANTHROPIC_API_KEY_FILE") or "missing")
    if not key_file.is_file() or not (key := key_file.read_text().strip()):
        print("There is no key. Put it in secrets/anthropic_api_key first.")
        return 2
    limit = Decimal(os.environ.get("MAX_USD", "3"))
    print(f"This calls the real Claude. Expected cost: about {EXPECTED_USD} US dollars. It stops near {limit}.")
    if input("Type yes to go on: ").strip() != "yes":
        return 1
    client = anthropic.Anthropic(api_key=key)
    try:
        score, judged = judge_all(client, limit / 3)
    except Unavailable as error:
        print(f"Claude is not available: {error}")
        return 1
    folder = Path(tempfile.mkdtemp(prefix="live-"))
    with running_database(f"live-{uuid.uuid4().hex[:8]}", folder) as database, running_graph() as graph:
        load_seed(database)
        database.admin(SHOP)
        embedder = Embedder(ROOT / ".local" / "assets" / "models" / "embedder")
        with database.session("ingest") as connection:
            store_bundled(connection, embedder, policies())
            connection.commit()
            load(connection, graph.connect("ingest"))
        results = answer_all(database, client, Search(embedder), Products(graph.connect()), limit - judged)
        report(database, results, score)
        print(f"{judged:.2f} US dollars for the test of the judges")
    return 0 if all(found == [] for found in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
