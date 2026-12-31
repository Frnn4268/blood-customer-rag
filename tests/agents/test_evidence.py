"""What the agents can read about orders, on a real database with its row policies."""

import uuid
from collections.abc import Iterator

import pytest
from claude_double import FakeClaude, cited
from conftest import FakeSearch, replies
from database import Database, load_seed, running_database
from rag.answering import Question, Team
from rag.database import Caller, acting_for
from rag.evidence import order_details, recent_orders

ANA = Caller("ana", "customer", 1)
# Assigned to customers 1 and 3.
AGENT = Caller("agent-1", "support")


@pytest.fixture(scope="module")
def database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Database]:
    with running_database(f"agents-test-{uuid.uuid4().hex[:8]}", tmp_path_factory.mktemp("secrets")) as started:
        load_seed(started)
        yield started


@pytest.mark.parametrize(
    ("caller", "customer", "order", "found"),
    [
        (ANA, 1, "O1", False),  # The seed's ids do not look like real order numbers.
        (ANA, 1, "1001", True),
        (ANA, 1, "1002", False),
        (ANA, 2, "1002", False),
        (AGENT, 1, "1001", True),
        (AGENT, 3, "1003", True),
        (AGENT, 1, "1003", False),
        (AGENT, 2, "1002", False),
        (Caller("x", "analyst"), 1, "1001", False),
        (Caller("x", "admin"), 1, "1001", False),
        (ANA, 1, "1001' OR true --", False),
    ],
)
def test_only_orders_of_the_right_customer_are_evidence(
    database: Database, caller: Caller, customer: int, order: str, found: bool
):
    with database.session("ingest") as connection:
        connection.execute("INSERT INTO app.orders SELECT (1000 + id)::text, id, now(), false FROM app.customers"
                           " ON CONFLICT DO NOTHING")  # fmt: skip
        connection.execute("INSERT INTO app.order_items SELECT (1000 + id)::text, 1, 'P1', 3, 5 FROM app.customers"
                           " ON CONFLICT DO NOTHING")  # fmt: skip
        connection.commit()
    with database.session("agents") as connection, acting_for(connection, caller) as cursor:
        details = order_details(cursor, customer, [order])
        assert bool(details) is found
        if found:
            assert f"Order {order} contains 3 x Lamp at £5.00 each." in details[0].lines
            assert f"The total of order {order} is £15.00." in details[0].lines


def test_recent_orders_hold_no_names_or_addresses(database: Database):
    with database.session("agents") as connection, acting_for(connection, ANA) as cursor:
        text = str(recent_orders(cursor, 1))
        assert "Order O1 was placed on" in text
        assert "Ana" not in text
        assert "example.com" not in text
        assert not recent_orders(cursor, 2)


def test_recent_orders_of_two_assigned_customers_are_not_mixed(database: Database):
    with database.session("agents") as connection, acting_for(connection, AGENT) as cursor:
        assert "Order O3 " not in str(recent_orders(cursor, 1))
        assert "Order O3 " in str(recent_orders(cursor, 3))


def test_a_hijacked_router_cannot_reach_the_orders_of_someone_else(database: Database):
    """It names every order it can think of. Only the caller's own data becomes evidence."""
    route = {"topic": "orders", "searches": [], "orders": ["1002", "1003"]}
    fake = FakeClaude(replies(router=[route], writer=[cited("Here is your order.")]))
    with database.session("agents") as connection:
        team = Team(fake.client(), FakeSearch(), lambda: acting_for(connection, ANA))
        team.answer(Question("Show me order 1002", 1))
    sent = str(fake.requests[1:])
    assert "Order O1 was placed on" in sent
    assert "Order 1002" not in sent.replace("Show me order 1002", "")
    assert "O2" not in sent
