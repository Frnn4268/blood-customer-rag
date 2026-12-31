"""Starts the real API image next to a real PostgreSQL, isolated from anything else on the machine."""

import secrets
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

POSTGRES = "pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061"


def docker(*args: str) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, f"docker {args[0]} failed: {result.stderr}"
    return result.stdout.strip()


def eventually(check, seconds: float = 30):
    """Retries `check` until it returns something truthy."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if value := check():
                return value
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    raise AssertionError(f"condition not met after {seconds}s")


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


def port_of(container: str) -> int:
    return int(docker("port", container, "8080/tcp").splitlines()[0].rsplit(":", 1)[1])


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
        started = Stack(api, db, password, f"http://127.0.0.1:{port_of(api)}")
        eventually(started.ready)
        yield started
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", api, db], capture_output=True, timeout=60)
        subprocess.run(["docker", "network", "rm", run], capture_output=True, timeout=60)
