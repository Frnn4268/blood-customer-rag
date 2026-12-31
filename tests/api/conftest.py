"""Starts the real API image next to a real PostgreSQL, isolated from anything else on the machine."""

import secrets
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from containers import POSTGRES, docker, eventually, port_of


@dataclass
class Stack:
    api: str
    db: str
    password: str
    url: str

    def ready(self) -> bool:
        return httpx.get(f"{self.url}/health/ready", timeout=5).status_code == 200

    def logs(self) -> str:
        result = subprocess.run(["docker", "logs", self.api], capture_output=True, text=True, timeout=30)
        return result.stderr


@pytest.fixture
def stack(tmp_path: Path):
    run = f"api-test-{uuid.uuid4().hex[:8]}"
    db, api, password = f"{run}-db", f"{run}-api", secrets.token_urlsafe(24)
    secret = tmp_path / "db-password"
    secret.write_text(password)
    secret.chmod(0o444)
    docker("network", "create", run)
    try:
        docker(
            "run", "-d", "--name", db, "--network", run, "--memory", "512m",
            "-e", "POSTGRES_PASSWORD_FILE=/run/secrets/db", "-v", f"{secret}:/run/secrets/db:ro", POSTGRES,
        )  # fmt: skip
        docker(
            "run", "-d", "--pull", "never", "--name", api, "--network", run, "-p", "127.0.0.1::8080",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", "128m", "--cpus", "1", "--pids-limit", "64",
            "-e", f"DB_HOST={db}", "-e", "DB_USER=postgres", "-e", "DB_NAME=postgres",
            "-e", "DB_PASSWORD_FILE=/run/secrets/db", "-v", f"{secret}:/run/secrets/db:ro", "blood-customer-rag/api",
        )  # fmt: skip
        started = Stack(api, db, password, f"http://127.0.0.1:{port_of(api, 8080)}")
        eventually(started.ready, retry_on=(httpx.TransportError,))
        yield started
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", api, db], capture_output=True, timeout=60)
        subprocess.run(["docker", "network", "rm", run], capture_output=True, timeout=60)
