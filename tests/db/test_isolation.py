"""Proves that PostgreSQL itself separates customers, whatever the services above it do."""

import psycopg
import pytest
from database import MIGRATIONS, Database, load_seed
from psycopg.errors import CheckViolation, InsufficientPrivilege

TABLES = ("customers", "orders", "order_items")
EVERYONE = {1, 2, 3, 10, 11, 12}

# Which customers each caller can see, in every table that holds customer data.
VISIBLE = {
    "customer sees only themselves": ({"role": "customer", "subject": "u1", "customer_id": 1}, {1}),
    "customer without an id sees nothing": ({"role": "customer", "subject": "u1"}, set()),
    "customer with an empty id sees nothing": ({"role": "customer", "subject": "u1", "customer_id": ""}, set()),
    "unknown customer sees nothing": ({"role": "customer", "subject": "u9", "customer_id": 999}, set()),
    "support sees assigned customers": ({"role": "support", "subject": "agent-1"}, {1, 3}),
    "support ignores a customer id": ({"role": "support", "subject": "agent-2", "customer_id": 1}, {2}),
    "unassigned support sees nothing": ({"role": "support", "subject": "agent-9"}, set()),
    "support without a subject sees nothing": ({"role": "support"}, set()),
    "analyst sees no person": ({"role": "analyst", "subject": "a", "customer_id": 1}, set()),
    "kb_editor sees no person": ({"role": "kb_editor", "subject": "k", "customer_id": 1}, set()),
    "auditor sees no person": ({"role": "auditor", "subject": "x", "customer_id": 1}, set()),
    "admin sees no person": ({"role": "admin", "subject": "x", "customer_id": 1}, set()),
    "unknown role sees nothing": ({"role": "root", "subject": "x", "customer_id": 1}, set()),
    "role is case-sensitive": ({"role": "Customer", "subject": "x", "customer_id": 1}, set()),
    "no context sees nothing": ({}, set()),
}


def visible(connection: psycopg.Connection, table: str) -> set[int]:
    query = {
        "customers": "SELECT id FROM app.customers",
        "orders": "SELECT customer_id FROM app.orders",
        "order_items": "SELECT substr(order_id, 2)::bigint FROM app.order_items",
    }[table]
    return {row[0] for row in connection.execute(query)}


@pytest.mark.parametrize("login", ["api", "agents"])
@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("case", VISIBLE)
def test_rows_visible_to_each_caller(database: Database, login: str, table: str, case: str):
    context, expected = VISIBLE[case]
    with database.session(login, **context) as connection:
        assert visible(connection, table) == expected


def test_context_ends_with_the_transaction(database: Database):
    """A pooled connection must not carry one caller's identity into the next request."""
    with database.session("api", role="customer", customer_id=1) as connection:
        assert visible(connection, "customers") == {1}
        connection.commit()
        assert visible(connection, "customers") == set()


def test_filters_cannot_widen_what_a_customer_sees(database: Database):
    with database.session("agents", role="customer", customer_id=1) as connection:
        rows = connection.execute("SELECT id FROM app.customers WHERE id = 2 OR true").fetchall()
        assert rows == [(1,)]


@pytest.mark.parametrize("login", ["api", "agents"])
@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO app.customers VALUES (99, 'x', 'x@x', 'x')",
        "UPDATE app.customers SET full_name = 'x'",
        "DELETE FROM app.orders",
        "TRUNCATE app.orders CASCADE",
        "ALTER TABLE app.customers DISABLE ROW LEVEL SECURITY",
        "DROP POLICY own_or_assigned ON app.customers",
        "CREATE TABLE app.x (id int)",
        "CREATE TABLE public.x (id int)",
        "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "SET ROLE migrator",
        "SET ROLE ingest_access",
        "SET ROLE reporting_owner",
        "SELECT * FROM pg_authid",
        "COPY app.customers TO PROGRAM 'cat'",
        "SELECT pg_read_file('/etc/passwd')",
    ],
)
def test_services_cannot_exceed_their_privileges(database: Database, login: str, statement: str):
    context = {"role": "customer", "customer_id": 1}
    with database.session(login, **context) as connection, pytest.raises(InsufficientPrivilege):
        connection.execute(statement)


def test_table_owner_is_also_restricted(database: Database):
    with database.session("migrator", role="customer", customer_id=1) as connection:
        assert visible(connection, "customers") == set()


def test_every_table_forces_row_level_security(database: Database):
    """Fails when a future migration adds a table and forgets its policies."""
    with database.session("migrator") as connection:
        unprotected = connection.execute("""
            SELECT c.oid::regclass::text FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast', 'public')
              AND c.relkind IN ('r', 'p') AND NOT (c.relrowsecurity AND c.relforcerowsecurity)
        """).fetchall()
    assert unprotected == []


def test_no_login_can_bypass_the_policies(database: Database):
    with database.session("migrator") as connection:
        powerful = connection.execute("""
            SELECT rolname FROM pg_roles
            WHERE (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
              AND rolname NOT LIKE 'pg\\_%' AND rolname <> 'postgres'
        """).fetchall()
    assert powerful == []


def test_analyst_sees_totals_only_for_large_groups(database: Database):
    with database.session("api", role="analyst") as connection:
        rows = connection.execute("SELECT country, customers, orders, revenue FROM reporting.sales_by_country")
        assert [(r[0], r[1], r[2], float(r[3])) for r in rows] == [("Guatemala", 5, 5, 100.0)]


@pytest.mark.parametrize("role", ["customer", "support", "kb_editor", "auditor", "admin", ""])
def test_other_roles_see_no_totals(database: Database, role: str):
    with database.session("api", role=role, subject="agent-1", customer_id=1) as connection:
        assert connection.execute("SELECT count(*) FROM reporting.sales_by_country").fetchone() == (0,)


def test_ingestion_loads_everything_but_cannot_delete(database: Database):
    with database.session("ingest") as connection:
        assert visible(connection, "customers") == EVERYONE
        with pytest.raises(InsufficientPrivilege):
            connection.execute("DELETE FROM app.customers")


RECORD = "INSERT INTO audit.events (action, resource, allowed) VALUES (%s, 'order:O1', true)"


def test_audit_records_the_real_caller(database: Database):
    with database.session("agents", role="support", subject="agent-1") as connection:
        connection.execute(RECORD, ("order.read",))
        connection.commit()
    with database.session("api", role="auditor", subject="x") as connection:
        row = connection.execute("SELECT db_user, subject, role FROM audit.events ORDER BY id DESC LIMIT 1").fetchone()
        assert row == ("agents", "agent-1", "support")


@pytest.mark.parametrize("column", ["subject", "role", "db_user", "occurred_at"])
def test_audit_identity_cannot_be_forged(database: Database, column: str):
    with database.session("api", role="customer", subject="u1") as connection, pytest.raises(InsufficientPrivilege):
        connection.execute(f"INSERT INTO audit.events (action, allowed, {column}) VALUES ('a.b', true, DEFAULT)")


def test_audit_rejects_free_text_actions(database: Database):
    with database.session("api") as connection, pytest.raises(CheckViolation):
        connection.execute(RECORD, ("card 4111 1111",))


@pytest.mark.parametrize("role", ["customer", "support", "analyst", "kb_editor", "admin", ""])
def test_only_auditors_read_the_audit_log(database: Database, role: str):
    with database.session("api", role=role, subject="agent-1") as connection:
        assert connection.execute("SELECT count(*) FROM audit.events").fetchone() == (0,)


@pytest.mark.parametrize("login", ["api", "agents", "migrator"])
@pytest.mark.parametrize(
    "statement", ["UPDATE audit.events SET allowed = false", "DELETE FROM audit.events", "TRUNCATE audit.events"]
)
def test_audit_log_is_append_only_even_for_its_owner(database: Database, login: str, statement: str):
    with database.session(login, role="auditor") as connection, pytest.raises(InsufficientPrivilege):
        connection.execute(statement)


def test_migrations_can_be_undone_and_repeated(database: Database):
    # Without its migration nobody could withdraw an uploaded document, so it has to go too.
    database.admin(
        "SELECT set_config('app.subject', 'eve', false); INSERT INTO kb.uploads (name, content) VALUES ('up', 'x');"
        " INSERT INTO kb.documents (id, title, origin, state, submitted_by, reviewed_by, content_sha256,"
        " embedding_model, upload_id) SELECT 'up', 'T', 'uploaded', 'published', 'eve', 'rita', repeat('a', 64), 'm',"
        " id FROM kb.uploads WHERE name = 'up'"
    )
    database.migrate("down")
    with database.session("ingest") as connection:
        assert connection.execute("SELECT 1 FROM kb.documents WHERE id = 'up'").fetchall() == []
    database.migrate("up")
    for _ in MIGRATIONS.glob("*.sql"):
        database.migrate("down")
    database.migrate("up")
    with database.session("api", role="customer", customer_id=1) as connection:
        assert visible(connection, "customers") == set()
    # Later tests need the sample data again.
    load_seed(database)
