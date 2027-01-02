"""Runs PostgreSQL the way every environment does: bootstrap once, then apply the migrations."""

import secrets
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from containers import DBMATE, POSTGRES, docker, eventually, port_of

DB = Path(__file__).parents[1] / "db"
MIGRATIONS = DB / "migrations"
LOGINS = ("migrator", "api", "agents", "ingest", "reports")

SEED = """
INSERT INTO app.customers VALUES
    (1, 'Ana Uno', 'ana@example.com', 'Guatemala'),
    (2, 'Beto Dos', 'beto@example.com', 'Guatemala'),
    (3, 'Caro Tres', 'caro@example.com', 'Malta');
INSERT INTO app.customers
    SELECT n, 'Customer ' || n, n || '@example.com', 'Guatemala' FROM generate_series(10, 12) AS n;
INSERT INTO app.support_assignments VALUES ('agent-1', 1), ('agent-1', 3), ('agent-2', 2);
INSERT INTO app.products VALUES ('P1', 'Lamp');
INSERT INTO app.orders SELECT 'O' || id, id, now(), false FROM app.customers;
INSERT INTO app.order_items SELECT 'O' || id, 1, 'P1', 2, 10 FROM app.customers;
"""


class Database:
    def __init__(self, name: str, passwords: dict[str, str]):
        self.name = name
        self.passwords = passwords
        self.port = port_of(name, 5432)

    @contextmanager
    def session(self, login: str, **context: object) -> Iterator[psycopg.Connection]:
        """Opens a transaction as `login`, sets the caller's context, and always rolls back."""
        with psycopg.connect(
            host="127.0.0.1", port=self.port, dbname="app", user=login, password=self.passwords[login]
        ) as connection:
            for key, value in context.items():
                connection.execute("SELECT set_config(%s, %s, true)", (f"app.{key}", str(value)))
            yield connection
            connection.rollback()

    def admin(self, statement: str) -> None:
        """Runs as the PostgreSQL administrator, which row policies do not limit. Only to prepare and clean up."""
        docker("exec", self.name, "psql", "-U", "postgres", "-d", "app", "-v", "ON_ERROR_STOP=1", "-qc", statement)

    def migrate(self, command: str) -> None:
        docker(
            "run", "--rm", "--network", f"container:{self.name}", "-v", f"{MIGRATIONS}:/db/migrations:ro",
            "-e", f"DATABASE_URL=postgres://migrator:{self.passwords['migrator']}@127.0.0.1:5432/app?sslmode=disable",
            DBMATE, "--no-dump-schema", command,
        )  # fmt: skip


@contextmanager
def running_database(name: str, folder: Path, *options: str, command: tuple[str, ...] = ()) -> Iterator[Database]:
    """Starts a disposable database with no tables. Its passwords are written to `folder`."""
    passwords = {login: secrets.token_urlsafe(24) for login in LOGINS}
    # A quote proves that the bootstrap script escapes passwords.
    passwords["ingest"] += "'"
    for login, password in passwords.items():
        (folder / f"db_{login}_password").write_text(password)
    (folder / "admin").write_text(secrets.token_urlsafe(24))
    folder.chmod(0o755)
    try:
        docker(
            "run", "-d", "--name", name, "--memory", "512m", "-p", "127.0.0.1::5432", "-v", f"{folder}:/run/secrets:ro",
            "-v", f"{DB / 'bootstrap.sh'}:/docker-entrypoint-initdb.d/bootstrap.sh:ro",
            "-e", "POSTGRES_PASSWORD_FILE=/run/secrets/admin", *options, POSTGRES, "postgres", *command,
        )  # fmt: skip
        started = Database(name, passwords)

        def accepts_logins() -> bool:
            with started.session("migrator"):
                return True

        eventually(accepts_logins, seconds=60, retry_on=(psycopg.OperationalError,))
        yield started
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=60)


def load_seed(database: Database) -> None:
    database.migrate("up")
    with database.session("ingest") as connection:
        connection.execute(SEED)
        connection.commit()
