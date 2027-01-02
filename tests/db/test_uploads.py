"""Who can send, approve, publish and withdraw documents, tried directly in SQL."""

import contextlib
import hashlib

import psycopg
import pytest
from database import Database

TEXT = "# T\n\n## S\n\nC\n"
VECTOR = "[" + ",".join(["0.1"] * 384) + "]"
EDITOR, REVIEWER = {"subject": "eve", "role": "kb_editor"}, {"subject": "rita", "role": "kb_editor"}
PUBLISH = (
    "INSERT INTO kb.documents (id, title, audience, origin, state, submitted_by, reviewed_by, content_sha256,"
    " embedding_model, upload_id) VALUES (%(id)s, 'T', %(audience)s, 'uploaded', 'published', %(by)s, %(reviewer)s,"
    " %(sha)s, 'm', %(upload)s)"
)
CHUNK = (
    "INSERT INTO kb.chunks (id, document_id, position, title, content, embedding)"
    " VALUES ('c', 'gifts', 0, 'T', 'C', %s)"
)


def run(database: Database, login: str, statement: str, values: object = (), **caller: str) -> list[tuple]:
    with database.session(login, **caller) as connection:
        cursor = connection.execute(statement, values)
        rows = cursor.fetchall() if cursor.description else []
        connection.commit()
        return rows


def move(database: Database, login: str, upload: str, state: str, **caller: str) -> int:
    with database.session(login, **caller) as connection:
        changed = connection.execute("UPDATE kb.uploads SET state = %s WHERE id = %s", (state, upload)).rowcount
        connection.commit()
        return changed


@pytest.fixture
def upload(database: Database):
    """A document that passed the inspection and waits for a reviewer."""
    sent = run(
        database,
        "api",
        "INSERT INTO kb.uploads (name, content) VALUES ('gifts', %s) RETURNING id::text",
        (TEXT,),
        **EDITOR,
    )[0][0]
    run(database, "ingest", "UPDATE kb.uploads SET state = 'pending', title = 'T', audience = 'public'")
    yield sent
    database.admin("DELETE FROM kb.documents; DELETE FROM kb.uploads")


def publication(upload: str, **changes: str) -> dict[str, str]:
    sha = hashlib.sha256(TEXT.encode()).hexdigest()
    return {
        "id": "gifts",
        "audience": "public",
        "by": "eve",
        "reviewer": "rita",
        "sha": sha,
        "upload": upload,
    } | changes


def test_a_document_is_read_only_after_a_second_person_approved_it(database: Database, upload: str):
    def found() -> int:
        return run(
            database,
            "agents",
            "SELECT count(*) FROM kb.chunks WHERE document_id = 'gifts'",
            subject="u",
            role="customer",
        )[0][0]

    assert found() == 0
    assert move(database, "api", upload, "approved", **REVIEWER) == 1
    run(database, "ingest", PUBLISH, publication(upload))
    run(database, "ingest", CHUNK, (VECTOR,))
    assert move(database, "ingest", upload, "published") == 1
    assert found() == 1
    assert run(database, "api", "SELECT submitted_by, decided_by FROM kb.uploads", **EDITOR) == [("eve", "rita")]

    assert move(database, "api", upload, "withdrawn", **EDITOR) == 1
    run(database, "api", "DELETE FROM kb.documents WHERE upload_id = %s", (upload,), **EDITOR)
    assert found() == 0


def test_nobody_approves_their_own(database: Database, upload: str):
    with pytest.raises(psycopg.errors.CheckViolation, match="nobody_approves_their_own"):
        move(database, "api", upload, "approved", **EDITOR)


@pytest.mark.parametrize("role", ["customer", "support", "analyst", "auditor", "admin", ""])
def test_only_editors_see_send_or_decide(database: Database, upload: str, role: str):
    caller = {"subject": "rita", "role": role, "customer_id": "1"}
    assert run(database, "api", "SELECT id FROM kb.uploads", **caller) == []
    assert move(database, "api", upload, "approved", **caller) == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(database, "api", "INSERT INTO kb.uploads (name, content) VALUES ('x', 'x')", **caller)


@pytest.mark.parametrize(
    ("login", "state"), [("ingest", "approved"), ("ingest", "published"), ("api", "published"), ("api", "pending")]
)
def test_no_step_can_be_skipped(database: Database, upload: str, login: str, state: str):
    # Either an error, or no row that this login may change.
    with contextlib.suppress(psycopg.errors.InsufficientPrivilege, psycopg.errors.ObjectNotInPrerequisiteState):
        assert move(database, login, upload, state, **REVIEWER) == 0
    assert run(database, "ingest", "SELECT state FROM kb.uploads") == [("pending",)]


@pytest.mark.parametrize(
    "changes",
    [{"sha": "a" * 64}, {"audience": "staff"}, {"id": "other"}, {"by": "mallory"}, {"reviewer": "mallory"}],
    ids=lambda changes: next(iter(changes)),
)
def test_only_what_was_approved_is_published(database: Database, upload: str, changes: dict):
    move(database, "api", upload, "approved", **REVIEWER)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(database, "ingest", PUBLISH, publication(upload, **changes))


def test_nothing_is_published_before_the_approval(database: Database, upload: str):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(database, "ingest", PUBLISH, publication(upload))


@pytest.mark.usefixtures("upload")
@pytest.mark.parametrize("login", ["api", "ingest", "agents"])
@pytest.mark.parametrize(
    "statement",
    ["UPDATE kb.uploads SET content = 'x'", "UPDATE kb.uploads SET submitted_by = 'x'", "DELETE FROM kb.uploads"],
)
def test_a_text_never_changes_after_it_was_sent(database: Database, login: str, statement: str):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(database, login, statement, **REVIEWER)


def test_the_api_cannot_remove_bundled_documents(database: Database, upload: str):
    bundled = PUBLISH.replace("'uploaded'", "'bundled'")
    run(database, "ingest", bundled, publication(upload, id="policy") | {"upload": None, "reviewer": None})
    run(database, "api", "DELETE FROM kb.documents", **EDITOR)
    assert run(database, "ingest", "SELECT id FROM kb.documents") == [("policy",)]
