"""The environment with its telemetry and a stand-in for Claude."""

import socket
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from containers import eventually
from database import SEED
from environment import Edge, running, signed_in


def free_port() -> str:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        return str(taken.getsockname()[1])


@pytest.fixture(scope="session")
def edge() -> Iterator[Edge]:
    # Docker has to know the port of the collector before the collector exists.
    ports = {"COLLECTOR_PORT": free_port(), "GRAFANA_PORT": "0"}
    files = ("compose.observability.yaml", "tests/edge/claude.yaml", "tests/telemetry/receiver.yaml")
    with tempfile.TemporaryDirectory(prefix="alerts-") as folder:
        address = Path(folder) / "url"
        address.write_text("http://receiver:8080/")
        # Alertmanager runs as another user.
        Path(folder).chmod(0o755)
        ports["ALERT_WEBHOOK_URL_FILE"] = str(address)
        with running(*files, key="not-a-real-key", **ports) as started:
            yield started


@pytest.fixture(scope="session")
def token(edge: Edge) -> str:
    edge.sql(SEED)
    identity = signed_in(edge)
    identity.add_user("customer-1", "customer", 1)
    eventually(lambda: edge.sql("SELECT 1 FROM chat.workers"), 60)
    token = identity.tokens("customer-1")["access_token"]
    # The first decision of a policy service that has just started can take too long.
    eventually(lambda: edge.get("/v1/customers/1", token).status_code == 200)
    return token


@pytest.fixture(scope="session")
def ask(edge: Edge, token: str) -> Callable[..., str]:
    """Asks, waits for the result, and returns the trace that the API stored."""

    def ask(text: str, **headers: str) -> str:
        bearer = {"authorization": f"Bearer {token}"}
        accepted = edge.http.post("/v1/customers/1/questions", json={"question": text}, headers=bearer | headers)
        assert accepted.status_code == 202, accepted.text
        where = accepted.headers["location"]
        eventually(lambda: edge.get(where, token).json()["state"] not in ("queued", "running"), 60)
        return edge.sql(f"SELECT trace_id FROM chat.questions WHERE id = '{accepted.json()['id']}'")

    return ask


@pytest.fixture(scope="session")
def grafana(edge: Edge) -> httpx.Client:
    password = (edge.credentials / "grafana_admin_password").read_text().strip()
    client = httpx.Client(base_url=f"http://{edge.address('grafana', 3000)}", auth=("admin", password), timeout=20)
    eventually(lambda: client.get("/api/health").status_code == 200, 90, retry_on=(httpx.TransportError,))
    return client
