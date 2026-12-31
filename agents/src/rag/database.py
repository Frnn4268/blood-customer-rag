"""Connections to PostgreSQL, and the caller's identity that its row policies need."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg


def connect() -> psycopg.Connection:
    """Uses the DB_* variables. The password comes from a file, as in the Blood API."""
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=os.environ.get("DB_PORT", "5432"),
        user=os.environ["DB_USER"],
        dbname=os.environ["DB_NAME"],
        password=Path(os.environ["DB_PASSWORD_FILE"]).read_text().strip(),
        # Encryption is only optional when someone asks for it by name.
        sslmode=os.environ.get("DB_SSLMODE", "verify-full"),
        sslrootcert=os.environ.get("DB_CA_FILE", "system"),
        connect_timeout=5,
    )


@dataclass(frozen=True)
class Caller:
    """Who is asking. Built only from a verified token."""

    subject: str
    role: str
    customer_id: int | None = None


@contextmanager
def acting_for(connection: psycopg.Connection, caller: Caller) -> Iterator[psycopg.Cursor]:
    """Opens a transaction in which PostgreSQL shows only what `caller` may see."""
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('app.subject', %s, true), set_config('app.role', %s, true),"
            " set_config('app.customer_id', %s, true)",
            (caller.subject, caller.role, str(caller.customer_id or "")),
        )
        yield cursor
