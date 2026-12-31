"""Nothing but a decision by the right person can change an order. Checked directly in SQL."""

import psycopg
import pytest
from database import Database

ANA = {"subject": "ana", "role": "customer", "customer_id": 1}
AGENT = {"subject": "agent-1", "role": "support"}  # Assigned to customers 1 and 3.
OTHER_AGENT = {"subject": "agent-2", "role": "support"}  # Assigned to customer 2.
CANCEL = "UPDATE app.orders SET cancelled = true WHERE id = 'O1'"
DECIDE = "UPDATE chat.requests SET state = %s WHERE id = %s"


@pytest.fixture
def request_id(database: Database) -> str:
    """A pending request of customer 1 to cancel order O1."""
    database.admin("TRUNCATE chat.requests, chat.questions CASCADE; UPDATE app.orders SET cancelled = false")
    with database.session("api", **ANA) as connection:
        question = connection.execute(
            "INSERT INTO chat.questions (customer_id, question) VALUES (1, 'Cancel O1') RETURNING id"
        ).fetchone()[0]
        connection.commit()
    with database.session("agents", **ANA) as connection:
        stored = connection.execute(
            "INSERT INTO chat.requests (question_id, kind, order_id, customer_id)"
            " VALUES (%s, 'cancel_order', 'O1', 1) RETURNING id",
            (question,),
        ).fetchone()[0]
        connection.commit()
    return stored


@pytest.mark.usefixtures("request_id")
@pytest.mark.parametrize("caller", [ANA, AGENT, OTHER_AGENT, {"subject": "x", "role": "admin"}])
def test_an_order_cannot_be_cancelled_without_approval(database: Database, caller: dict):
    with database.session("api", **caller) as connection:
        assert connection.execute(CANCEL).rowcount == 0


def test_an_approved_order_can_be_cancelled_but_not_restored(database: Database, request_id: str):
    with database.session("api", **AGENT) as connection:
        assert connection.execute(DECIDE, ("approved", request_id)).rowcount == 1
        assert connection.execute(CANCEL).rowcount == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("UPDATE app.orders SET cancelled = false WHERE id = 'O1'")


def test_a_rejected_request_does_not_allow_it(database: Database, request_id: str):
    with database.session("api", **AGENT) as connection:
        connection.execute(DECIDE, ("rejected", request_id))
        assert connection.execute(CANCEL).rowcount == 0


@pytest.mark.parametrize("caller", [ANA, OTHER_AGENT, {"subject": "x", "role": "admin"}, {}])
def test_only_assigned_support_decides(database: Database, request_id: str, caller: dict):
    with database.session("api", **caller) as connection:
        assert connection.execute(DECIDE, ("approved", request_id)).rowcount == 0


def test_a_decision_is_final(database: Database, request_id: str):
    with database.session("api", **AGENT) as connection:
        connection.execute(DECIDE, ("rejected", request_id))
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            connection.execute(DECIDE, ("approved", request_id))


def test_nobody_decides_their_own_request(database: Database, request_id: str):
    database.admin(
        "ALTER TABLE chat.requests DISABLE TRIGGER stamp; UPDATE chat.requests SET requested_by = 'agent-1';"
        " ALTER TABLE chat.requests ENABLE TRIGGER stamp"
    )
    with database.session("api", **AGENT) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(DECIDE, ("approved", request_id))


@pytest.mark.usefixtures("request_id")
@pytest.mark.parametrize(
    ("columns", "values"),
    [
        ("question_id, kind, order_id, customer_id", "'cancel_order', 'O2', 1"),
        ("question_id, kind, order_id, customer_id", "'cancel_order', 'O2', 2"),
        ("question_id, kind, order_id, customer_id, state", "'cancel_order', 'O1', 1, 'approved'"),
        ("question_id, kind, order_id, customer_id, requested_by", "'cancel_order', 'O1', 1, 'agent-1'"),
    ],
)
def test_the_agents_can_only_propose_for_the_person_who_asked(database: Database, columns: str, values: str):
    with database.session("agents", **ANA) as connection:
        question = connection.execute("SELECT question_id FROM chat.requests").fetchone()[0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(f"INSERT INTO chat.requests ({columns}) VALUES ('{question}', {values})")


@pytest.mark.usefixtures("request_id")
@pytest.mark.parametrize(
    "statement", [CANCEL, "UPDATE chat.requests SET state = 'approved'", "DELETE FROM chat.requests"]
)
def test_the_agents_can_neither_decide_nor_cancel(database: Database, statement: str):
    with database.session("agents", **ANA) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(statement)
