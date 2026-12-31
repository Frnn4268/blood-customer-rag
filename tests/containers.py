"""Helpers shared by the tests that run real containers."""

import subprocess
import time

POSTGRES = "pgvector/pgvector:pg17@sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061"
DBMATE = "ghcr.io/amacneil/dbmate:2.39.0@sha256:cf738768465232029c7f74bf0512f8e7d3a50e074ee59dcdc36843b5916b46a4"


def docker(*args: str) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, f"docker {args[0]} failed: {result.stderr}"
    return result.stdout.strip()


def eventually(check, seconds: float = 30, retry_on: tuple[type[Exception], ...] = ()):
    """Retries `check` until it returns something truthy."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if value := check():
                return value
        except retry_on:
            pass
        time.sleep(0.2)
    raise AssertionError(f"condition not met after {seconds}s")


def port_of(container: str, port: int) -> int:
    return int(docker("port", container, f"{port}/tcp").splitlines()[0].rsplit(":", 1)[1])
