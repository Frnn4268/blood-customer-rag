"""Who can read, add and publish documents, tried directly in SQL."""

import psycopg
import pytest
from database import Database

VECTOR = "[" + ",".join(["0.1"] * 384) + "]"
DOCUMENT = (
    "INSERT INTO kb.documents (id, title, audience, origin, state, submitted_by, reviewed_by, expires_at,"
    " content_sha256, embedding_model) VALUES (%s, 'T', %s, %s, %s, %s, %s, now() + %s::interval, %s, 'm')"
)
CHUNK = "INSERT INTO kb.chunks (id, document_id, position, title, content, embedding) VALUES (%s, %s, 0, 'T', 'C', %s)"


@pytest.fixture(scope="module", autouse=True)
def documents(database: Database):
    rows = [
        ("public", "public", "bundled", "published", None),
        ("staff", "staff", "bundled", "published", None),
        ("expired", "public", "bundled", "published", "-1 day"),
        ("pending", "public", "uploaded", "pending", None),
        ("rejected-bundled", "public", "bundled", "rejected", None),
    ]
    with database.session("ingest") as connection:
        for name, audience, origin, state, expires in rows:
            connection.execute(DOCUMENT, (name, audience, origin, state, "someone", None, expires, "a" * 64))
            connection.execute(CHUNK, (name, name, VECTOR))
        connection.commit()


@pytest.mark.parametrize(
    ("role", "visible"),
    [
        ("customer", ["public"]), ("analyst", ["public"]), ("support", ["public", "staff"]),
        ("kb_editor", ["public", "staff"]), ("auditor", []), ("admin", []), ("", []), ("root", []),
    ],
)  # fmt: skip
def test_agents_read_only_published_documents_for_the_callers_role(database: Database, role: str, visible: list[str]):
    with database.session("agents", subject="u1", role=role, customer_id=1) as connection:
        for table, column in (("documents", "id"), ("chunks", "document_id")):
            rows = connection.execute(f"SELECT {column} FROM kb.{table} ORDER BY 1").fetchall()
            assert [row[0] for row in rows] == visible


def test_agents_see_nothing_without_a_caller(database: Database):
    with database.session("agents") as connection:
        assert connection.execute("SELECT count(*) FROM kb.chunks").fetchone() == (0,)


@pytest.mark.parametrize(
    "values",
    [
        ("up", "public", "uploaded", "published", "eve", None),
        ("up", "public", "uploaded", "published", "eve", "mallory"),
        ("up", "public", "uploaded", "pending", "eve", "mallory"),
        ("up", "public", "bundled", "published", "eve", "eve"),
    ],
    ids=["no reviewer", "invented reviewer", "reviewed before review", "own reviewer"],
)
def test_ingestion_cannot_publish_an_upload(database: Database, values: tuple):
    with database.session("ingest") as connection, pytest.raises(psycopg.Error, match=r"policy|constraint"):
        connection.execute(DOCUMENT, (*values, None, "a" * 64))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE kb.documents SET state = 'published'",
        "UPDATE kb.chunks SET content = 'x'",
        "DELETE FROM kb.chunks",
        "TRUNCATE kb.documents CASCADE",
    ],
)
@pytest.mark.parametrize("login", ["ingest", "agents"])
def test_stored_documents_cannot_be_changed(database: Database, login: str, statement: str):
    session = database.session(login, subject="u1", role="kb_editor")
    with session as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(statement)


def test_ingestion_replaces_only_bundled_documents(database: Database):
    with database.session("ingest") as connection:
        connection.execute("DELETE FROM kb.documents")
        assert connection.execute("SELECT id FROM kb.documents").fetchall() == [("pending",)]


def test_the_api_cannot_read_or_add_stored_documents(database: Database):
    for statement in (
        "SELECT title FROM kb.documents",
        "SELECT 1 FROM kb.chunks",
        "INSERT INTO kb.documents (id) VALUES ('x')",
    ):
        session = database.session("api", subject="u1", role="kb_editor")
        with session as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(statement)
