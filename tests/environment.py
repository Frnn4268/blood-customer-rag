"""Runs the whole Compose environment under its own name, ports and credentials."""

import os
import shutil
import ssl
import subprocess
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
from containers import eventually
from identity import LocalIdentity

ROOT = Path(__file__).parents[1]


class Edge:
    def __init__(self, credentials: Path, files: tuple[str, ...] = ()):
        self.credentials = credentials
        self.project = f"edge-test-{uuid.uuid4().hex[:8]}"
        self.environment = os.environ | {
            "CREDENTIALS_DIR": str(credentials), "GATEWAY_PORT": "0", "IDENTITY_PORT": "0",
            "COMPOSE_PROJECT_NAME": self.project,
            "COMPOSE_FILE": ":".join(["compose.yaml", *files]),
            # Never the owner's key: these tests must not cost money.
            "ANTHROPIC_API_KEY_FILE": "",
        }  # fmt: skip

    def compose(self, *args: str, stdin: str | None = None) -> str:
        result = subprocess.run(
            ["docker", "compose", *args],
            cwd=ROOT, env=self.environment, input=stdin, capture_output=True, text=True, timeout=300,
        )  # fmt: skip
        assert result.returncode == 0, f"docker compose {args[0]} failed: {result.stderr[-3000:]}"
        return result.stdout

    def address(self, service: str, port: int) -> str:
        return self.compose("port", service, str(port)).strip()

    def connect(self) -> None:
        """Ports change when a container is restarted, so they are read again."""
        self.url = f"https://localhost:{self.address('gateway', 8443).rsplit(':', 1)[1]}"
        trust = ssl.create_default_context(cafile=str(self.credentials / "gateway.crt"))
        self.http = httpx.Client(base_url=self.url, verify=trust, timeout=15)

    def get(self, path: str, token: str | None = None, headers: list[tuple[str, str]] | None = None) -> httpx.Response:
        bearer = [("authorization", f"Bearer {token}")] if token else []
        return self.http.get(path, headers=bearer + (headers or []))

    def sql(self, statement: str) -> str:
        return self.compose(
            "exec", "-T", "db", "psql", "-U", "postgres", "-d", "app", "-v", "ON_ERROR_STOP=1", "-Atq", stdin=statement
        ).strip()


@contextmanager
def running(*files: str, key: str = "", **variables: str) -> Iterator[Edge]:
    """`files` are added to compose.yaml. `key` goes to the agents, and has to be an invented one."""
    # Docker Desktop shares the home and temporary folders, and pytest's own folder is private to one user.
    folder = Path(tempfile.mkdtemp(prefix="edge-credentials-"))
    subprocess.run([ROOT / "scripts" / "local-credentials.sh", folder], check=True, timeout=30)
    started = Edge(folder, files)
    if key:
        (folder / "invented_key").write_text(key)
        started.environment["ANTHROPIC_API_KEY_FILE"] = str(folder / "invented_key")
    started.environment |= variables
    try:
        started.compose("up", "-d", "--wait", "--wait-timeout", "240", "--pull", "missing", "--no-build")
        started.connect()
        eventually(lambda: started.get("/health/live").status_code == 200, retry_on=(httpx.TransportError,))
        yield started
    finally:
        subprocess.run(
            ["docker", "compose", "down", "-v", "--timeout", "3"],
            cwd=ROOT, env=started.environment, capture_output=True, timeout=120,
        )  # fmt: skip
        shutil.rmtree(folder)


def signed_in(edge: Edge) -> LocalIdentity:
    password = (edge.credentials / "keycloak_admin_password").read_text().strip()
    keycloak = LocalIdentity(f"http://{edge.address('identity', 8080)}", password)
    keycloak.add_client("demo")
    return keycloak
