"""Rehearses `docs/operations/aws.md#restoring-the-database`: back to the second before the damage, on a new server.

Amazon RDS keeps a daily copy and the log of every change. Here PostgreSQL does the same by itself.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from containers import POSTGRES, docker, eventually
from database import Database, load_seed, running_database

ARCHIVE = ("-c", "archive_mode=on", "-c", "archive_command=cp %p /backup/log/%f")
COUNTS = "SELECT (SELECT count(*) FROM app.customers), (SELECT count(*) FROM app.orders)"
# The same as in the guide.
FORGOTTEN = """
SELECT substring(resource FROM '[0-9]+$')::bigint FROM audit.events
WHERE action = 'customers.forget' AND occurred_at > %s ORDER BY id
"""


@pytest.fixture
def old(tmp_path: Path) -> Iterator[tuple[Database, str]]:
    name = f"restore-test-{uuid.uuid4().hex[:8]}"
    docker("volume", "create", name)
    try:
        with running_database(name, tmp_path, "-v", f"{name}:/backup", command=ARCHIVE) as started:
            docker("exec", "-u", "root", name, "install", "-d", "-o", "postgres", "/backup/log", "/backup/data")
            load_seed(started)
            yield started, name
    finally:
        docker("volume", "rm", name)


def ask(database: Database, statement: str, *values: object) -> list[tuple]:
    with administrator(database) as connection:
        return connection.execute(statement, values).fetchall()


def administrator(database: Database) -> psycopg.Connection:
    password = docker("exec", database.name, "cat", "/run/secrets/admin")
    return psycopg.connect(
        host="127.0.0.1", port=database.port, dbname="app", user="postgres", password=password, autocommit=True
    )


def forget(database: Database, customer: int) -> None:
    with psycopg.connect(
        host="127.0.0.1", port=database.port, dbname="app", user="migrator", password=database.passwords["migrator"]
    ) as connection:
        connection.execute("SELECT set_config('app.subject', 'operator', true)")
        connection.execute("SELECT app.forget_customer(%s)", (customer,))


def test_a_restored_database_has_everything_until_the_damage(old: tuple[Database, str], tmp_path: Path):
    before, volume = old
    docker("exec", "-u", "postgres", volume, "pg_basebackup", "-D", "/backup/data", "-c", "fast")
    before.admin("INSERT INTO app.orders VALUES ('AFTER-COPY', 1, now(), false)")
    expected = ask(before, COUNTS)
    good = ask(before, "SELECT clock_timestamp()")[0][0]

    # After that second somebody asks to be deleted, and then everything breaks.
    forget(before, 3)
    before.admin("TRUNCATE app.orders CASCADE")
    before.admin("SELECT pg_switch_wal()")
    log = "SELECT last_archived_wal >= pg_walfile_name(pg_current_wal_lsn() - 1) FROM pg_stat_archiver"
    eventually(lambda: ask(before, log)[0][0])

    docker("exec", "-u", "postgres", volume, "touch", "/backup/data/recovery.signal")
    name = f"{volume}-new"
    docker(
        "run", "-d", "--name", name, "--memory", "512m", "-p", "127.0.0.1::5432", "-v", f"{volume}:/backup",
        "-v", f"{tmp_path}:/run/secrets:ro", "-e", "PGDATA=/backup/data", POSTGRES, "postgres",
        "-c", "restore_command=cp /backup/log/%f %p", "-c", f"recovery_target_time={good.isoformat()}",
        "-c", "recovery_target_action=promote",
    )  # fmt: skip
    try:
        after = Database(name, before.passwords)
        eventually(lambda: ask(after, "SELECT NOT pg_is_in_recovery()")[0][0], 60, retry_on=(psycopg.OperationalError,))
        assert ask(after, COUNTS) == expected
        assert ask(after, "SELECT id FROM app.orders WHERE id = 'AFTER-COPY'")

        # The services sign in with the passwords of before, and still see only what they may.
        with after.session("api", role="customer", subject="ana", customer_id=1) as connection:
            assert connection.execute("SELECT full_name FROM app.customers").fetchall() == [("Ana Uno",)]

        # The new server does not know who asked to be deleted in the meantime. The old one does.
        name_of = "SELECT full_name FROM app.customers WHERE id = 3"
        assert ask(after, name_of) == [("Caro Tres",)]
        again = [customer for (customer,) in ask(before, FORGOTTEN, good)]
        assert again == [3]
        for customer in again:
            forget(after, customer)
        assert ask(after, name_of) == [("Deleted customer",)]
    finally:
        docker("rm", "-f", "-v", name)
