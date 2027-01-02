"""Inspects the documents that editors send, and publishes those that a second person approved.

`python -m rag.documents` waits for them. It opens no port, and no model decides anything here.
"""

import json
import os
import signal
import threading
from collections.abc import Callable
from functools import cache
from pathlib import Path

import psycopg

from rag import knowledge
from rag.database import connect
from rag.models import EMBEDDING_MODEL, Embedder, as_vector

NEXT = (
    "SELECT id::text, name, content, submitted_by, decided_by FROM kb.uploads WHERE state = %s"
    " ORDER BY created_at LIMIT 1"
)


def log(level: str, message: str, **fields: object) -> None:
    """Never pass the text of a document."""
    print(json.dumps({"level": level, "msg": message, **fields}), flush=True)


def _bundled(connection: psycopg.Connection, name: str) -> bool:
    found = connection.execute("SELECT 1 FROM kb.documents WHERE id = %s AND origin = 'bundled'", (name,))
    return found.fetchone() is not None


def _refuse(connection: psycopg.Connection, upload: str, problem: str) -> None:
    connection.execute(
        "UPDATE kb.uploads SET state = 'refused', problem = %s WHERE id = %s AND state IN ('inspecting', 'approved')",
        (problem, upload),
    )
    # The problem can quote the document.
    log("info", "document refused", document=upload)


def inspect(connection: psycopg.Connection) -> bool:
    """Checks one new document and hands it to the reviewers. Returns False if there was none."""
    with connection.transaction():
        row = connection.execute(f"{NEXT} FOR UPDATE SKIP LOCKED", ("inspecting",)).fetchone()
        if row is None:
            return False
        upload, name, content, *_ = row
        if _bundled(connection, name):
            _refuse(connection, upload, "a document of the repository has this name")
            return True
        try:
            document = knowledge.parse(name, content.encode())
        except knowledge.RejectedDocument as error:
            _refuse(connection, upload, str(error))
            return True
        connection.execute(
            "UPDATE kb.uploads SET state = 'pending', title = %s, audience = %s, warnings = %s WHERE id = %s",
            (document.title, document.audience, list(document.warnings), upload),
        )
        log("info", "document waits for a reviewer", document=upload, warnings=len(document.warnings))
        return True


def publish(connection: psycopg.Connection, embedder: Callable[[], Embedder]) -> bool:
    """Stores one approved document, in place of an earlier one with its name. Returns False if there was none."""
    row = connection.execute(NEXT, ("approved",)).fetchone()
    if row is None:
        return False
    upload, name, content, author, reviewer = row
    # If this document makes the service fail, this line says which one to withdraw.
    log("info", "publishing document", document=upload)
    try:
        document = knowledge.parse(name, content.encode())
    except knowledge.RejectedDocument as error:
        # The rules became stricter after its inspection.
        _refuse(connection, upload, str(error))
        return True
    # Slow, so it comes before the lock. Otherwise nobody could withdraw the document meanwhile.
    vectors = embedder().passages([c.title for c in document.chunks], [c.content for c in document.chunks])
    with connection.transaction():
        approved = "SELECT 1 FROM kb.uploads WHERE id = %s AND state = 'approved' FOR UPDATE"
        if connection.execute(approved, (upload,)).fetchone() is None:
            return True
        if _bundled(connection, name):
            _refuse(connection, upload, "a document of the repository has this name")
            return True
        # Before the older document itself, in the order in which a withdrawal takes them. Else both could wait forever.
        connection.execute("UPDATE kb.uploads SET state = 'replaced' WHERE name = %s AND state = 'published'", (name,))
        connection.execute("DELETE FROM kb.documents WHERE id = %s AND upload_id IS NOT NULL", (name,))
        connection.execute(
            "INSERT INTO kb.documents (id, title, audience, origin, state, submitted_by, reviewed_by, warnings,"
            " content_sha256, embedding_model, upload_id)"
            " VALUES (%s, %s, %s, 'uploaded', 'published', %s, %s, %s, %s, %s, %s)",
            (
                name, document.title, document.audience, author, reviewer, list(document.warnings), document.sha256,
                EMBEDDING_MODEL, upload,
            ),
        )  # fmt: skip
        for position, (chunk, vector) in enumerate(zip(document.chunks, vectors, strict=True)):
            connection.execute(
                "INSERT INTO kb.chunks (id, document_id, position, title, content, embedding)"
                " VALUES (%s, %s, %s, %s, %s, %s::vector)",
                (chunk.id, name, position, chunk.title, chunk.content, as_vector(vector)),
            )
        connection.execute("UPDATE kb.uploads SET state = 'published' WHERE id = %s", (upload,))
        log("info", "document published", document=upload, sections=len(document.chunks))
        return True


def main() -> None:
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())

    @cache
    def embedder() -> Embedder:
        """Loaded with the first document, because it takes most of the memory."""
        return Embedder(Path(os.environ.get("ASSETS_DIR", "/assets")) / "models" / "embedder")

    while not stop.is_set():
        try:
            with connect() as connection:
                connection.autocommit = True
                while not stop.is_set():
                    if not (inspect(connection) or publish(connection, embedder)):
                        stop.wait(1)
        except Exception as error:
            # A lost database must not end the service. The text of the error can hold a document.
            log("error", "work failed", kind=type(error).__name__)
            stop.wait(5)


if __name__ == "__main__":
    main()
