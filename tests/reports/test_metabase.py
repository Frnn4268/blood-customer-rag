"""Does the prepared Metabase show numbers, and can it reach nothing else?"""

import subprocess
import sys
from collections.abc import Iterator

import httpx
import pytest
from containers import eventually
from database import SEED
from environment import ROOT, Edge, running

SETUP = ROOT / "scripts" / "setup-metabase.py"
FILL = (
    SEED
    + """
INSERT INTO chat.model_calls (agent, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                              cost_usd, milliseconds, outcome)
VALUES ('writer', 'opus', 10, 1, 0, 0, 0.25, 5, 'end_turn');
"""
)


@pytest.fixture(scope="module")
def edge() -> Iterator[Edge]:
    with running("compose.reports.yaml", REPORTS_PORT="0") as started:
        started.sql(FILL)
        yield started


@pytest.fixture(scope="module")
def metabase(edge: Edge) -> httpx.Client:
    url = f"http://{edge.address('metabase', 3000)}"
    said = [
        subprocess.run([sys.executable, SETUP, url, edge.credentials], capture_output=True, text=True, timeout=300)
        for _ in range(2)
    ]
    assert [run.returncode for run in said] == [0, 0], said
    assert "already" in said[1].stdout
    client = httpx.Client(base_url=url, timeout=60)
    password = (edge.credentials / "metabase_admin_password").read_text().strip()
    session = client.post("/api/session", json={"username": "admin@example.com", "password": password}).json()["id"]
    client.headers["x-metabase-session"] = session
    return client


def run(metabase: httpx.Client, query: str) -> dict:
    database = metabase.get("/api/database").json()["data"][0]["id"]
    body = {"type": "native", "database": database, "native": {"query": query}}
    return metabase.post("/api/dataset", json=body).json()


def test_every_card_of_the_dashboard_works(metabase: httpx.Client):
    board = next(b for b in metabase.get("/api/dashboard").json() if b["name"] == "Cost and results")
    cards = [c["card"] for c in metabase.get(f"/api/dashboard/{board['id']}").json()["dashcards"]]
    assert len(cards) == 6
    rows = {}
    for card in cards:
        result = metabase.post(f"/api/card/{card['id']}/query").json()
        assert result["status"] == "completed", result.get("error")
        rows[card["name"]] = result["data"]["rows"]
    assert rows["Cost by model"] == [["opus", 0.25]]
    assert rows["Sales by country"] == [["Guatemala", 5, 5, 100]]


@pytest.mark.parametrize(
    "query",
    [
        "SELECT email FROM app.customers",
        "SELECT question FROM chat.questions",
        "SET default_transaction_read_only = off; DELETE FROM chat.model_calls",
        "SELECT pg_read_file('/run/secrets/db.key')",
    ],
)
def test_a_person_in_metabase_cannot_reach_the_data(metabase: httpx.Client, query: str):
    result = run(metabase, query)
    assert result["status"] == "failed"
    assert "permission denied" in result["error"], result["error"]


def test_only_the_reporting_views_are_listed(metabase: httpx.Client):
    database = metabase.get("/api/database").json()["data"][0]["id"]

    def views() -> set[str]:
        tables = metabase.get(f"/api/database/{database}/metadata").json()["tables"]
        return {f"{table['schema']}.{table['name']}" for table in tables}

    expected = {"sales_by_country", "usage_by_day", "questions_by_day", "cost_by_customer"}
    assert eventually(views, 90) == {f"reporting.{view}" for view in expected}


@pytest.mark.usefixtures("metabase")
def test_its_database_keeps_dashboards_and_no_readable_password(edge: Edge):
    def sql(query: str) -> str:
        return edge.compose("exec", "-T", "metabase-db", "psql", "-U", "metabase", "-Atc", query)

    assert "Cost and results" in sql("SELECT name FROM report_dashboard")
    stored = sql("SELECT details FROM metabase_database")
    assert stored.strip()
    assert (edge.credentials / "db_reports_password").read_text().strip() not in stored


def test_nothing_is_shown_without_signing_in(metabase: httpx.Client):
    assert httpx.get(metabase.base_url.join("/api/dashboard")).status_code == 401
