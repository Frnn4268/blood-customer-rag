"""The path from the API to PostgreSQL: encrypted, and recovering by itself."""

import subprocess

from conftest import Edge
from containers import eventually


def test_every_network_connection_is_encrypted(edge: Edge, tokens: dict[str, str]):
    assert edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 200
    rows = edge.sql(
        "SELECT DISTINCT usename, ssl, version FROM pg_stat_ssl JOIN pg_stat_activity USING (pid)"
        " WHERE client_addr IS NOT NULL"
    )
    assert rows == "api|t|TLSv1.3"


def try_login(edge: Edge, user: str, secret: str, database: str, sslmode: str) -> str:
    """Connects from PgBouncer's container, the only one that shares a network with the database."""
    password = (edge.credentials / f"{secret}_password").read_text().strip()
    url = f"host=db user={user} dbname={database} sslmode={sslmode} sslrootcert=/run/secrets/db.crt"
    result = subprocess.run(
        ["docker", "exec", "-e", f"PGPASSWORD={password}", f"{edge.project}-pgbouncer-1",
         "psql", url, "-Atc", "SELECT 1"],
        capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    return result.stdout.strip() or result.stderr


def test_the_database_accepts_only_service_logins_with_tls(edge: Edge):
    assert try_login(edge, "api", "db_api", "app", "verify-full") == "1"
    refused = "no pg_hba.conf entry"
    assert refused in try_login(edge, "api", "db_api", "app", "disable")
    assert refused in try_login(edge, "postgres", "postgres_admin", "app", "verify-full")
    assert refused in try_login(edge, "api", "db_api", "postgres", "verify-full")


def test_limits_survive_the_connection_pool(edge: Edge):
    settings = edge.sql(
        "SELECT rolname, array_to_string(setconfig, ',') FROM pg_db_role_setting JOIN pg_roles r ON r.oid = setrole"
        " ORDER BY rolname"
    )
    assert settings.splitlines() == [
        "agents|statement_timeout=10s,idle_in_transaction_session_timeout=10s",
        "api|statement_timeout=3s,idle_in_transaction_session_timeout=5s,TimeZone=UTC",
        "reports|app.role=analyst,default_transaction_read_only=on,statement_timeout=30s",
    ]


def test_the_api_recovers_after_a_database_restart(edge: Edge, tokens: dict[str, str]):
    edge.compose("stop", "--timeout", "5", "db")
    try:
        assert edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 503
        assert edge.get("/health/live").status_code == 200
    finally:
        edge.compose("start", "db")
    eventually(lambda: edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 200)
