"""What the login for reports can see, checked directly in SQL."""

import psycopg
import pytest
from database import Database

VIEWS = ("sales_by_country", "usage_by_day", "questions_by_day", "cost_by_customer")
FILL = """
TRUNCATE chat.requests, chat.questions, chat.model_calls;
SELECT set_config('app.subject', 'ana', false), set_config('app.role', 'customer', false),
       set_config('app.customer_id', '1', false);
INSERT INTO chat.questions (id, customer_id, question) VALUES ('00000000-0000-4000-8000-000000000001', 1, 'PRIVATE');
UPDATE chat.questions SET state = 'abstained', finished_at = now(), reason = 'rejected: PRIVATE words of a judge';
INSERT INTO chat.model_calls (question_id, agent, model, input_tokens, output_tokens, cache_read_tokens,
                              cache_write_tokens, cost_usd, milliseconds, outcome)
SELECT '00000000-0000-4000-8000-000000000001', 'router', 'haiku', 10, 1, 0, 0, 0.25, 5, 'end_turn'
FROM generate_series(1, 2);
"""


@pytest.fixture
def used(database: Database):
    database.admin(FILL)
    yield database
    database.admin("TRUNCATE chat.requests, chat.questions, chat.model_calls")


def test_reports_have_numbers_and_no_texts(used: Database):
    with used.session("reports", role="analyst") as connection:
        seen = {view: connection.execute(f"SELECT * FROM reporting.{view}").fetchall() for view in VIEWS}
    assert [row[1:5] for row in seen["usage_by_day"]] == [("router", "haiku", 2, 0)]
    assert [row[1:] for row in seen["questions_by_day"]] == [("abstained", "rejected", 1)]
    assert [(row[0], row[1], float(row[2])) for row in seen["cost_by_customer"]] == [(1, 1, 0.5)]
    assert seen["sales_by_country"]
    for private in ("PRIVATE", "ana", "Ana"):
        assert private not in str(seen)


@pytest.mark.parametrize("table", ["chat.questions", "chat.model_calls", "app.customers", "app.orders", "audit.events"])
def test_reports_cannot_read_the_tables(database: Database, table: str):
    with database.session("reports") as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(f"SELECT count(*) FROM {table}")


def test_reports_cannot_write(database: Database):
    with database.session("reports") as connection:
        connection.execute("SET TRANSACTION READ WRITE")
        for right in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            for view in VIEWS:
                query = "SELECT has_table_privilege(%s, %s)"
                assert connection.execute(query, (f"reporting.{view}", right)).fetchone() == (False,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("CREATE TABLE public.mine (x int)")


@pytest.mark.parametrize("view", ["questions_by_day", "cost_by_customer"])
@pytest.mark.parametrize("login", ["api", "agents", "ingest"])
def test_only_reports_read_the_detailed_views(database: Database, login: str, view: str):
    with database.session(login, role="admin") as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(f"SELECT * FROM reporting.{view}")


@pytest.mark.parametrize("column", ["question", "answer", "subject", "citations"])
def test_the_owner_of_the_views_cannot_read_texts_or_people(database: Database, column: str):
    with database.session("migrator") as connection:
        query = "SELECT has_column_privilege('reporting_owner', 'chat.questions', %s, 'SELECT')"
        assert connection.execute(query, (column,)).fetchone() == (False,)
