"""Runs FalkorDB with the same start script, users and encryption as the Compose environment."""

import os
import subprocess
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from containers import docker, eventually, port_of
from falkordb import FalkorDB
from rag.graph import connect
from redis.exceptions import RedisError

ROOT = Path(__file__).parents[1]
IMAGE = "falkordb/falkordb:6.4.0@sha256:581f33b16b77e4eaf07ad5c862c470d02bd53113b06aad9b8030620e730d8977"


class Graph:
    def __init__(self, name: str, credentials: Path):
        self.name = name
        self.credentials = credentials
        self.port = port_of(name, 6379)

    def connect(self, user: str = "agents", **changed: str) -> FalkorDB:
        """Connects as the product does. `changed` replaces some of its variables."""
        usual = {
            "GRAPH_HOST": "localhost",
            "GRAPH_PORT": str(self.port),
            "GRAPH_USER": user,
            "GRAPH_PASSWORD_FILE": str(self.credentials / f"graph_{user}_password"),
            "GRAPH_CA_FILE": str(self.credentials / "graph.crt"),
        }
        with patch.dict(os.environ, usual | changed):
            return connect()


@contextmanager
def running_graph() -> Iterator[Graph]:
    name = f"graph-test-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix="graph-credentials-") as folder:
        subprocess.run([ROOT / "scripts" / "local-credentials.sh", folder], check=True, timeout=30)
        Path(folder).chmod(0o755)
        try:
            docker(
                "run", "-d", "--name", name, "--user", "999:999", "--read-only", "--cap-drop", "ALL",
                "--tmpfs", "/tmp:mode=1777",  # noqa: S108
                "--tmpfs", "/var/lib/falkordb/data:uid=999", "--memory", "512m",
                "-p", "127.0.0.1::6379", "-v", f"{folder}:/run/secrets:ro",
                "-v", f"{ROOT / 'deploy' / 'compose' / 'graph.sh'}:/graph.sh:ro",
                "--entrypoint", "/bin/sh", IMAGE, "/graph.sh",
            )  # fmt: skip
            started = Graph(name, Path(folder))
            eventually(lambda: started.connect("ingest").connection.ping(), retry_on=(RedisError, OSError))
            yield started
        finally:
            subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=60)
