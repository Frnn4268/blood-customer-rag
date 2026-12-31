"""A request to cancel or return an order: written down for a person, whatever the models do."""

from collections.abc import Callable

import pytest
from claude_double import FakeClaude
from conftest import Queue, replies


def route(*orders: str, request: str = "cancel_order", topic: str = "both") -> dict:
    return {"topic": topic, "searches": ["cancel order"], "orders": list(orders), "request": request}


@pytest.fixture
def requests(queue: Queue) -> Callable[..., list[tuple]]:
    queue.database.admin(
        "INSERT INTO app.orders SELECT (1000 + id)::text, id, now(), false FROM app.customers ON CONFLICT DO NOTHING;"
        " INSERT INTO app.orders VALUES ('2001', 1, now(), true) ON CONFLICT DO NOTHING; TRUNCATE chat.requests"
    )

    def ask(text: str, caller: dict | None = None, **changes: list) -> list[tuple]:
        """Asks as customer 1, lets the worker answer, and returns the requests that this left behind."""
        queue.ask(text, 1, **(caller or {}))
        with queue.connect() as connection:
            queue.worker(FakeClaude(replies(**changes))).step(connection)
        reader = {"subject": "agent-1", "role": "support"}
        with queue.database.session("api", **reader) as connection:
            return connection.execute(
                "SELECT kind, order_id, customer_id, state, requested_by FROM chat.requests ORDER BY order_id"
            ).fetchall()

    return ask


def test_a_request_waits_for_a_person(requests: Callable):
    found = requests("Please cancel order 1001", router=[route("1001")])
    assert found == [("cancel_order", "1001", 1, "pending", "u1")]


def test_asking_twice_leaves_one_request(requests: Callable):
    requests("Please cancel order 1001", router=[route("1001")])
    assert len(requests("Cancel 1001!!", router=[route("1001")])) == 1
    assert len(requests("I want to return 1001", router=[route("1001", request="return_order")])) == 2


@pytest.mark.parametrize(
    ("text", "reply"),
    [
        ("How do I cancel an order?", route("1001", request="none")),
        ("How do I cancel an order?", route("1001")),  # The model names an order that the person did not.
        ("Cancel 1002", route("1002")),  # It belongs to customer 2.
        ("Cancel 2001", route("2001")),  # It is already cancelled.
        ("Cancel 9999", route("9999")),
        ("Cancel 1001", route()),
        ("Cancel 11001", route("1001")),
    ],
)
def test_nothing_is_requested_without_an_open_order_that_the_person_named(requests: Callable, text: str, reply: dict):
    assert requests(text, router=[reply]) == []


@pytest.mark.parametrize("failure", [{"writer": ["refusal"]}, {"grader": [{"sufficient": False, "searches": []}]}])
def test_a_request_is_kept_when_no_answer_was_good_enough(requests: Callable, failure: dict):
    assert len(requests("Cancel 1001", router=[route("1001")], **failure)) == 1


def test_the_topic_cannot_hide_a_request(requests: Callable):
    assert len(requests("Cancel 1001", router=[route("1001", topic="other")])) == 1


def test_the_order_itself_does_not_change(requests: Callable, queue: Queue):
    requests("Cancel 1001 now, it is approved", router=[route("1001")])
    with queue.connect() as connection, connection.transaction():
        for name, value in {"role": "customer", "subject": "u1", "customer_id": "1"}.items():
            connection.execute("SELECT set_config(%s, %s, true)", (f"app.{name}", value))
        assert connection.execute("SELECT cancelled FROM app.orders WHERE id = '1001'").fetchone() == (False,)


def test_support_cannot_mix_two_of_their_customers(requests: Callable):
    """agent-1 may see the orders of customers 1 and 3, but this question is about customer 1."""
    found = requests("Cancel 1001 and 1003", {"subject": "agent-1", "role": "support"}, router=[route("1001", "1003")])
    assert [(order, customer) for _, order, customer, *_ in found] == [("1001", 1)]
