"""Deleting the data of a person who asks for it."""

import psycopg
import pytest
from database import Database

QUESTION = "00000000-0000-4000-8000-00000000000"
FILL = f"""
SELECT set_config('app.subject', 'ana', false), set_config('app.role', 'customer', false);
INSERT INTO chat.questions (id, customer_id, question)
VALUES ('{QUESTION}1', 1, 'My lamp?'), ('{QUESTION}2', 2, 'Mine?');
INSERT INTO chat.requests (question_id, kind, order_id, customer_id) VALUES ('{QUESTION}1', 'cancel_order', 'O1', 1);
INSERT INTO chat.model_calls (question_id, agent, model, input_tokens, output_tokens, cache_read_tokens,
                              cache_write_tokens, cost_usd, milliseconds, outcome)
VALUES ('{QUESTION}1', 'router', 'haiku', 10, 1, 0, 0, 0.25, 5, 'end_turn');
"""
CLEAN = """
TRUNCATE chat.requests, chat.questions, chat.model_calls;
UPDATE app.customers SET full_name = 'Ana Uno', email = 'ana@example.com' WHERE id = 1;
INSERT INTO app.support_assignments VALUES ('agent-1', 1) ON CONFLICT DO NOTHING;
"""


@pytest.fixture
def used(database: Database):
    database.admin(FILL)
    yield database
    database.admin(CLEAN)


def test_nothing_says_who_a_forgotten_customer_was(used: Database):
    with psycopg.connect(
        host="127.0.0.1", port=used.port, dbname="app", user="migrator", password=used.passwords["migrator"]
    ) as connection:
        connection.execute("SELECT set_config('app.subject', 'operator', true)")
        connection.execute("SELECT app.forget_customer(1)")

    with used.session("api", role="support", subject="agent-1") as connection:
        assert connection.execute("SELECT id FROM app.customers").fetchall() == [(3,)]
    with used.session("api", role="customer", subject="ana", customer_id=1) as connection:
        assert connection.execute("SELECT full_name, email FROM app.customers").fetchall() == [
            ("Deleted customer", "deleted-1@example.invalid")
        ]
        # Accounting still has the order.
        assert connection.execute("SELECT id FROM app.orders").fetchall() == [("O1",)]
    with used.session("reports", role="analyst") as connection:
        # The cost stays, and the question of the other customer too.
        assert float(connection.execute("SELECT sum(cost_usd) FROM reporting.usage_by_day").fetchone()[0]) == 0.25
        assert connection.execute("SELECT customer_id FROM reporting.cost_by_customer").fetchall() == []
        assert connection.execute("SELECT sum(questions) FROM reporting.questions_by_day").fetchone()[0] == 1
    with used.session("api", role="auditor", subject="auditor") as connection:
        assert connection.execute(
            "SELECT subject, db_user, resource FROM audit.events WHERE action = 'customers.forget'"
        ).fetchall() == [("operator", "migrator", "customers/1")]


def test_it_needs_a_name_and_a_customer(database: Database):
    with database.session("migrator") as connection, pytest.raises(psycopg.errors.RaiseException, match="your name"):
        connection.execute("SELECT app.forget_customer(1)")
    with (
        database.session("migrator", subject="operator") as connection,
        pytest.raises(psycopg.errors.RaiseException, match="does not exist"),
    ):
        connection.execute("SELECT app.forget_customer(999)")


@pytest.mark.parametrize("login", ["api", "agents", "ingest", "reports"])
def test_no_service_can_do_it(database: Database, login: str):
    with (
        database.session(login, role="admin", subject="x") as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute("SELECT app.forget_customer(1)")
