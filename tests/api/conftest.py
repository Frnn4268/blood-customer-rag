"""Starts the real API image next to a real PostgreSQL, isolated from anything else on the machine."""

import subprocess
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from containers import docker, eventually, port_of
from database import Database, load_seed, running_database


@dataclass
class Stack:
    api: str
    database: Database
    url: str

    @property
    def db(self) -> str:
        return self.database.name

    def ready(self) -> bool:
        return httpx.get(f"{self.url}/health/ready", timeout=5).status_code == 200

    def get(self, path: str, role: str = "", subject: str = "", customer_id: object = "", **headers: str):
        """Sends the identity headers that Envoy writes after it verifies a token."""
        identity = {"x-auth-role": role, "x-auth-subject": subject, "x-auth-customer-id": str(customer_id)}
        return httpx.get(self.url + path, headers={k: v for k, v in identity.items() if v} | headers, timeout=10)

    def post(self, path: str, body: object, role: str = "", subject: str = "", customer_id: object = ""):
        identity = {"x-auth-role": role, "x-auth-subject": subject, "x-auth-customer-id": str(customer_id)}
        raw = {"content": body} if isinstance(body, bytes) else {"json": body}
        return httpx.post(self.url + path, headers={k: v for k, v in identity.items() if v}, timeout=10, **raw)

    def ask(self, customer: int, body: object, **caller: object):
        return self.post(f"/v1/customers/{customer}/questions", body, **caller)

    def logs(self) -> str:
        result = subprocess.run(["docker", "logs", self.api], capture_output=True, text=True, timeout=30)
        return result.stderr


@contextmanager
def running_api(folder: Path) -> Iterator[Stack]:
    run = f"api-test-{uuid.uuid4().hex[:8]}"
    api = f"{run}-api"
    docker("network", "create", run)
    try:
        with running_database(f"{run}-db", folder, "--network", run) as database:
            docker(
                "run", "-d", "--pull", "never", "--name", api, "--network", run, "-p", "127.0.0.1::8080",
                "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--memory", "128m", "--cpus", "1", "--pids-limit", "64",
                "-e", f"DB_HOST={database.name}", "-e", "DB_USER=api", "-e", "DB_NAME=app",
                "-e", "DB_PASSWORD_FILE=/run/secrets/db_api_password",
                "-v", f"{folder / 'db_api_password'}:/run/secrets/db_api_password:ro", "blood-customer-rag/api",
            )  # fmt: skip
            stack = Stack(api, database, f"http://127.0.0.1:{port_of(api, 8080)}")
            eventually(stack.ready, retry_on=(httpx.TransportError,))
            yield stack
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", api], capture_output=True, timeout=60)
        subprocess.run(["docker", "network", "rm", run], capture_output=True, timeout=60)


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[Stack]:
    """A private copy for tests that break something."""
    with running_api(tmp_path) as started:
        yield started


@pytest.fixture(scope="session")
def service(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    """Shared by tests that only read, with the tables and sample data loaded."""
    with running_api(tmp_path_factory.mktemp("secrets")) as started:
        load_seed(started.database)
        yield started
