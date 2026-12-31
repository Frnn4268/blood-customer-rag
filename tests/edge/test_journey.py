"""One question through everything that a customer uses. Only Claude itself is a stand-in."""

from collections.abc import Iterator

import pytest
from conftest import Edge
from containers import eventually

WITH_CLAUDE = ("-f", "compose.yaml", "-f", "tests/edge/claude.yaml")


@pytest.fixture(scope="module")
def answering(edge: Edge) -> Iterator[Edge]:
    key = edge.credentials / "stand_in_key"
    key.write_text("not-a-real-key")
    usual = edge.environment
    edge.environment = usual | {"ANTHROPIC_API_KEY_FILE": str(key)}
    try:
        edge.compose(*WITH_CLAUDE, "up", "-d", "--no-build", "--no-deps", "claude", "agents")
        eventually(lambda: edge.sql("SELECT 1 FROM chat.workers WHERE seen_at > now() - interval '30 seconds'"), 60)
        yield edge
    finally:
        edge.compose(*WITH_CLAUDE, "rm", "-sf", "claude")
        edge.environment = usual
        edge.compose("up", "-d", "--no-build", "--no-deps", "agents")
        edge.sql(
            "TRUNCATE chat.requests, chat.workers, chat.questions, chat.model_calls;"
            " UPDATE app.orders SET cancelled = false"
        )


def ask(edge: Edge, token: str, text: str) -> dict:
    """Asks and waits, as a client does."""
    headers = {"authorization": f"Bearer {token}"}
    accepted = edge.http.post("/v1/customers/1/questions", json={"question": text}, headers=headers)
    assert accepted.status_code == 202

    def finished() -> dict | None:
        found = edge.get(accepted.headers["location"], token).json()
        return found if found["state"] not in ("queued", "running") else None

    return eventually(finished, 60)


def test_a_customer_gets_an_answer_with_its_source(answering: Edge, tokens: dict[str, str]):
    found = ask(answering, tokens["customer-1"], "What did I order?")
    assert (found["state"], found["answer"]) == ("answered", "This is your order.[1]")
    assert found["citations"][0]["source"] == "orders:1"
    assert "Order O1" in found["citations"][0]["quote"]
    rated = answering.http.post(
        f"/v1/questions/{found['id']}/feedback",
        json={"helpful": True},
        headers={"authorization": f"Bearer {tokens['customer-1']}"},
    )
    assert rated.status_code == 204
    assert answering.sql("SELECT string_agg(agent, ',' ORDER BY agent) FROM chat.model_calls") == (
        "judge-faithful,judge-safe,judge-useful,router,writer"
    )
    assert answering.sql("SELECT count(*) FROM audit.events WHERE action = 'question.answer'") == "1"


def test_a_cancellation_goes_from_the_question_to_the_order(answering: Edge, tokens: dict[str, str]):
    def cancelled() -> bool:
        return answering.get("/v1/orders/O1", tokens["customer-1"]).json()["cancelled"]

    assert ask(answering, tokens["customer-1"], "Cancel O1")["state"] == "answered"
    request = answering.get("/v1/requests", tokens["support"]).json()["items"][0]
    assert (request["question"], request["state"], cancelled()) == ("Cancel O1", "pending", False)
    decided = answering.http.post(
        f"/v1/requests/{request['id']}/decision",
        json={"approve": True},
        headers={"authorization": f"Bearer {tokens['support']}"},
    )
    assert decided.status_code == 200
    assert cancelled()


def test_logs_hold_no_text_of_a_question_or_an_answer(answering: Edge, tokens: dict[str, str]):
    ask(answering, tokens["customer-1"], "Where is my PRIVATEWORD?")
    logs = answering.compose("logs", "--no-log-prefix")
    assert "question finished" in logs
    assert "PRIVATEWORD" not in logs
    assert "This is your order" not in logs
