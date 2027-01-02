"""Changing the password of every login with `db/passwords.sh`, as the chart does before an upgrade."""

import uuid
from pathlib import Path

import psycopg
import pytest
from containers import docker
from database import DB, LOGINS, Database, running_database


def signs_in(database: Database, login: str) -> bool:
    try:
        with database.session(login):
            return True
    except psycopg.OperationalError as error:
        if "password authentication failed" not in str(error):
            raise
        return False


def change(database: Database) -> None:
    docker("cp", str(DB / "passwords.sh"), f"{database.name}:/passwords.sh")
    docker("exec", "-e", "POSTGRES_USER=postgres", database.name, "bash", "/passwords.sh")


def test_every_login_gets_the_new_password_and_loses_the_old_one(tmp_path: Path):
    with running_database(f"password-test-{uuid.uuid4().hex[:8]}", tmp_path) as database:
        change(database)
        assert all(signs_in(database, login) for login in LOGINS), "the same passwords have to go on working"

        old = dict(database.passwords)
        # Signs that SQL could take for the end of the text.
        new = {login: f"new'{login}\\" for login in LOGINS}
        for login, password in new.items():
            (tmp_path / f"db_{login}_password").write_text(password)
        change(database)
        for login in LOGINS:
            assert not signs_in(database, login), login
        database.passwords = new
        assert all(signs_in(database, login) for login in LOGINS)

        # One that is missing must not leave half of them changed.
        for login in LOGINS:
            (tmp_path / f"db_{login}_password").write_text(old[login])
        (tmp_path / "db_reports_password").unlink()
        with pytest.raises(AssertionError, match="no password for reports"):
            change(database)
        assert all(signs_in(database, login) for login in LOGINS)
