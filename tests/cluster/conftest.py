"""Installs the chart in a disposable kind cluster, next to a database and a sign-in server outside its namespace."""

import base64
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from containers import docker, eventually
from database import SEED

ROOT = Path(__file__).parents[2]
CHART = ROOT / "deploy" / "chart"
FLUX = ROOT / "deploy" / "flux"
NODE = "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
SPACE = "customer-rag"
ISSUER = "https://identity.example.com/realms/rag"
GRAFANA_PASSWORD = secrets.token_hex(16)


def run(*command: object, stdin: str | None = None, timeout: int = 600, **variables: str) -> str:
    done = subprocess.run(
        [str(part) for part in command], input=stdin, capture_output=True, text=True, timeout=timeout,
        env=os.environ | variables,
    )  # fmt: skip
    assert done.returncode == 0, f"{command[0]} {command[1]} failed: {done.stdout[-2000:]}{done.stderr[-3000:]}"
    return done.stdout


class Cluster:
    def __init__(self, name: str, folder: Path):
        self.name = name
        self.folder = folder
        self.settings = str(folder / "kubeconfig")
        self.url = ""
        self.trust = ssl.create_default_context()

    def kubectl(self, *command: object, stdin: str | None = None) -> str:
        """Never the user's own clusters: the file with the connection belongs to this one."""
        return run("kubectl", "--kubeconfig", self.settings, "--context", f"kind-{self.name}", *command, stdin=stdin)

    def helm(self, *command: object) -> str:
        return run("helm", "--kubeconfig", self.settings, "--kube-context", f"kind-{self.name}", *command, timeout=900)

    def apply(self, *objects: dict) -> None:
        self.kubectl("apply", "-f", "-", stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": objects}))

    def sql(self, statement: str) -> str:
        return self.kubectl(
            "exec", "-i", "-n", "outside", "db", "--", "psql", "-U", "postgres", "-d", "app", "-Atq",
            "-v", "ON_ERROR_STOP=1", stdin=statement,
        ).strip()  # fmt: skip

    @contextmanager
    def tunnel(self, service: str, port: int) -> Iterator[int]:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            local = free.getsockname()[1]
        tunnel = subprocess.Popen(
            ["kubectl", "--kubeconfig", self.settings, "-n", SPACE, "port-forward", f"service/{service}",
             f"{local}:{port}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            yield local
        finally:
            tunnel.terminate()

    def get(self, path: str, token: str = "") -> httpx.Response:
        headers = {"authorization": f"Bearer {token}"} if token else {}
        return httpx.get(self.url + path, headers=headers, verify=self.trust, timeout=15)


def certificate(folder: Path, name: str, *hosts: str) -> tuple[str, str]:
    run("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
        "-keyout", folder / f"{name}.key", "-out", folder / f"{name}.crt", "-subj", f"/CN={name}",
        "-addext", "subjectAltName=" + ",".join(f"DNS:{host}" for host in hosts),
        "-addext", "basicConstraints=critical,CA:FALSE")  # fmt: skip
    return (folder / f"{name}.crt").read_text(), (folder / f"{name}.key").read_text()


def encoded(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Signer:
    """Plays the sign-in server: its key signs the tokens of these tests."""

    def __init__(self, folder: Path):
        self.key = folder / "signer.pem"
        run("openssl", "genrsa", "-out", self.key, "2048")
        modulus = run("openssl", "rsa", "-in", self.key, "-noout", "-modulus").strip().split("=")[1]
        key = {"kty": "RSA", "alg": "RS256", "use": "sig", "kid": "test", "e": "AQAB"}
        self.keys = json.dumps({"keys": [key | {"n": encoded(bytes.fromhex(modulus))}]})

    def token(self, role: str, customer: str | None = None) -> str:
        claims = {"iss": ISSUER, "aud": "rag-api", "sub": f"{role}-{customer}", "exp": int(time.time()) + 3600}
        claims |= {"app_role": role} | ({"customer_id": customer} if customer else {})
        parts = [encoded(json.dumps(part).encode()) for part in ({"alg": "RS256", "kid": "test"}, claims)]
        signed = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", self.key], input=".".join(parts).encode(), capture_output=True,
            check=True,
        )  # fmt: skip
        return ".".join([*parts, encoded(signed.stdout)])


@contextmanager
def running_cluster(folder: Path) -> Iterator[Cluster]:
    name = f"rag-test-{uuid.uuid4().hex[:6]}"
    cluster = Cluster(name, folder)
    try:
        run("kind", "create", "cluster", "--name", name, "--image", NODE,
            "--kubeconfig", cluster.settings, "--wait", "180s")  # fmt: skip
        yield cluster
    finally:
        subprocess.run(["kind", "delete", "cluster", "--name", name, "--kubeconfig", cluster.settings], check=False)


def loaded(cluster: Cluster, image: str) -> str:
    """Copies an image of this repository into the node and returns a name with its digest."""
    node = f"{cluster.name}-control-plane"
    run("kind", "load", "docker-image", f"blood-customer-rag/{image}", "--name", cluster.name)
    tag = f"docker.io/blood-customer-rag/{image}:latest"
    listed = docker("exec", node, "ctr", "-n", "k8s.io", "images", "ls", f"name=={tag}")
    name = f"ghcr.io/frnn4268/blood-customer-rag/{image}@{re.search(r'sha256:[0-9a-f]{64}', listed)[0]}"
    docker("exec", node, "ctr", "-n", "k8s.io", "images", "tag", tag, name)
    return name


def secret(name: str, namespace: str = SPACE, **data: str) -> dict:
    files = {key.replace("__", "."): value for key, value in data.items()}
    return {
        "apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": namespace}, "stringData": files,
    }  # fmt: skip


@pytest.fixture(scope="session")
def signer(tmp_path_factory: pytest.TempPathFactory) -> Signer:
    return Signer(tmp_path_factory.mktemp("signer"))


@pytest.fixture(scope="session")
def cluster(tmp_path_factory: pytest.TempPathFactory, signer: Signer) -> Iterator[Cluster]:
    folder = tmp_path_factory.mktemp("cluster")
    logins = ("migrator", "api", "agents", "ingest", "reports")
    password = {name: secrets.token_hex(16) for name in (*logins, "admin", "superuser", "graph_agents", "graph_ingest")}
    outside_crt, outside_key = certificate(folder, "outside", "db.outside.svc", "identity.outside.svc")
    gateway_crt, gateway_key = certificate(folder, "gateway", "localhost")
    graph_crt, graph_key = certificate(folder, "graph", "graph")

    with running_cluster(folder) as started:
        started.kubectl("create", "namespace", "outside")
        started.apply(
            secret("tls", "outside", tls__crt=outside_crt, tls__key=outside_key),
            secret("db", "outside", superuser=password["superuser"], admin=password["admin"]),
        )
        started.kubectl("apply", "-f", ROOT / "tests" / "cluster" / "outside.yaml")
        keys = json.dumps({"data": {"keys.json": signer.keys}})
        started.kubectl("patch", "configmap", "identity", "-n", "outside", "--type", "merge", "-p", keys)

        namespace = (FLUX / "app" / "namespace.yaml").read_text().replace("${database_cidr}", "10.0.0.0/8")
        started.kubectl("apply", "-f", "-", stdin=namespace)
        images = (FLUX / "app" / "admission.yaml").read_text().split("\n---\n")
        started.kubectl("apply", "-f", "-", stdin="\n---\n".join(images[:2]))
        started.apply(
            secret("gateway-tls", gateway__crt=gateway_crt, gateway__key=gateway_key),
            secret("graph-tls", graph__crt=graph_crt, graph__key=graph_key),
            secret("graph", graph_agents_password=password["graph_agents"],
                   graph_ingest_password=password["graph_ingest"]),
            secret("api", db_api_password=password["api"]),
            secret("agents", db_agents_password=password["agents"], graph_agents_password=password["graph_agents"]),
            secret("ingest", db_ingest_password=password["ingest"], graph_ingest_password=password["graph_ingest"]),
            secret("grafana", grafana_admin_password=GRAFANA_PASSWORD),
            secret("migrate", db_migrator_password=password["migrator"]),
            secret("bootstrap", postgres_admin_password=password["admin"],
                   **{f"db_{login}_password": password[login] for login in logins}),
        )  # fmt: skip
        values = {
            "images": {name: loaded(started, name) for name in ("api", "agents", "ingest")},
            "identity": {"issuer": ISSUER, "jwksUri": "https://identity.outside.svc/keys", "ca": outside_crt,
                         "cidrs": ["10.0.0.0/8"]},
            "database": {"host": "db.outside.svc", "ca": outside_crt, "cidrs": ["10.0.0.0/8"],
                         "adminUser": "rag_admin"},
            "gateway": {"replicas": {"min": 1, "max": 1}, "trustedProxies": 0},
            "api": {"replicas": {"min": 1, "max": 1}},
            "agents": {"replicas": 1},
            "telemetry": {"enabled": True, "storage": {"size": "1Gi"}},
        }  # fmt: skip
        (folder / "values.json").write_text(json.dumps(values))
        started.kubectl("apply", "-f", FLUX / "platform" / "node-logs.yaml")
        started.kubectl("wait", "-n", "outside", "pod", "--all", "--for=condition=Ready", "--timeout=300s")
        try:
            started.helm(
                "install", "rag", CHART, "-n", SPACE, "-f", folder / "values.json", "--wait", "--timeout", "6m"
            )
        except AssertionError as error:
            state = started.kubectl("get", "pods,jobs", "-n", SPACE)
            logs = "".join(
                started.kubectl("logs", "-n", SPACE, pod, "--all-containers", "--tail=8", "--ignore-errors")
                for pod in started.kubectl("get", "pods", "-n", SPACE, "-o", "name").split()
            )
            raise AssertionError(f"{error}\n{state}\n{logs[-4000:]}") from None
        started.sql(SEED)

        with started.tunnel("gateway", 443) as port:
            started.url = f"https://localhost:{port}"
            started.trust = ssl.create_default_context(cafile=str(folder / "gateway.crt"))
            eventually(lambda: started.get("/health/live").status_code == 200, retry_on=(httpx.TransportError,))
            yield started


@pytest.fixture(scope="session")
def grafana(cluster: Cluster) -> Iterator[httpx.Client]:
    with cluster.tunnel("grafana", 3000) as port:
        client = httpx.Client(base_url=f"http://localhost:{port}", auth=("admin", GRAFANA_PASSWORD), timeout=20)
        eventually(lambda: client.get("/api/health").status_code == 200, retry_on=(httpx.TransportError,))
        yield client
