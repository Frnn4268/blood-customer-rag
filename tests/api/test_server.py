"""Black-box tests of the API image. They check behavior, so they would also fit another language."""

import http.client
import json
import random
import socket
import subprocess
import threading
import time

import httpx
import pytest
from conftest import Stack
from containers import docker, eventually

HOST = b"Host: x\r\n"
POST = b"POST /health/ready HTTP/1.1\r\n" + HOST

REFUSED = {
    "length and chunked together": (POST + b"Content-Length: 4\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n", {400}),
    "two different lengths": (POST + b"Content-Length: 2\r\nContent-Length: 9\r\n\r\n{}", {400}),
    "unknown transfer encoding": (POST + b"Transfer-Encoding: xchunked\r\n\r\n0\r\n\r\n", {400, 501}),
    "negative length": (POST + b"Content-Length: -1\r\n\r\n", {400}),
    "overflowing length": (POST + b"Content-Length: 99999999999999999999999\r\n\r\n", {400, 413}),
    "overflowing chunk": (POST + b"Transfer-Encoding: chunked\r\n\r\nffffffffffffffffff\r\nx", {400, 413}),
    "missing host": (b"GET /health/live HTTP/1.1\r\n\r\n", {400}),
    "two hosts": (b"GET /health/live HTTP/1.1\r\n" + HOST + HOST + b"\r\n", {400}),
    "space before colon": (b"GET /health/live HTTP/1.1\r\nHost : x\r\n\r\n", {400}),
    "bare line feed": (b"GET /health/live HTTP/1.1\nHost: x\n\n", {400}),
    "oversized header": (b"GET /health/live HTTP/1.1\r\n" + HOST + b"A: " + b"a" * 40_000 + b"\r\n\r\n", {431}),
    "too many headers": (b"GET /health/live HTTP/1.1\r\n" + HOST + b"A: 1\r\n" * 200 + b"\r\n", {431}),
    "invalid path bytes": (b"GET /\xff\xfe HTTP/1.1\r\n" + HOST + b"\r\n", {400}),
    "path traversal": (b"GET /../../etc/passwd HTTP/1.1\r\n" + HOST + b"\r\n", {400, 404}),
}


def raw(stack: Stack, payload: bytes, timeout: float = 3) -> bytes:
    """Sends exact bytes, which an HTTP client would refuse to build."""
    port = int(stack.url.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port), timeout) as connection:
        received = b""
        try:
            connection.sendall(payload)
            connection.shutdown(socket.SHUT_WR)
            while chunk := connection.recv(65536):
                received += chunk
        except OSError:  # The server may close first, which is a valid answer to garbage.
            pass
        return received


def running(stack: Stack) -> bool:
    return docker("inspect", "-f", "{{.State.Running}} {{.RestartCount}}", stack.api) == "true 0"


def test_serves_health_with_security_headers(stack: Stack):
    live = httpx.get(f"{stack.url}/health/live")
    assert (live.status_code, live.json()) == (200, {"status": "ok"})
    assert live.headers["cache-control"] == "no-store"
    assert live.headers["x-content-type-options"] == "nosniff"
    assert httpx.get(f"{stack.url}/health/ready").json() == {"status": "ready"}


def test_errors_use_problem_details(stack: Stack):
    for method, path, status in (("GET", "/nope", 404), ("POST", "/health/live", 405)):
        response = httpx.request(method, stack.url + path)
        assert response.status_code == status
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["status"] == status


def test_logs_are_json_without_secrets_or_raw_paths(stack: Stack):
    httpx.get(f"{stack.url}/customers/ana@example.com?card=4111")
    logs = eventually(lambda: "unmatched" in stack.logs() and stack.logs())
    assert all(isinstance(json.loads(line), dict) for line in logs.splitlines())
    for forbidden in (stack.database.passwords["api"], "ana@example.com", "4111"):
        assert forbidden not in logs


def test_trace_id_reaches_the_log(stack: Stack):
    trace = "4bf92f3577b34da6a3ce929d0e0e4736"
    httpx.get(f"{stack.url}/health/live", headers={"traceparent": f"00-{trace}-00f067aa0ba902b7-01"})
    eventually(lambda: trace in stack.logs())


def test_hostile_requests_are_refused_and_never_stop_the_server(stack: Stack):
    for name, (payload, allowed) in REFUSED.items():
        response = raw(stack, payload)
        assert response.count(b"HTTP/1.1 ") == 1, f"{name}: expected one response, got {response[:200]!r}"
        assert int(response.split(b" ", 2)[1]) in allowed, f"{name}: {response[:80]!r}"
    assert running(stack)


def test_random_mutations_never_stop_the_server(stack: Stack):
    """A runtime trap in Blood ends the whole process, so one bad request could affect everyone."""
    rng = random.Random(7)
    base = b"GET /health/live?a=1 HTTP/1.1\r\n" + HOST + b"Traceparent: 00-aa-bb-01\r\nContent-Length: 2\r\n\r\n{}"
    for _ in range(1500):
        payload = bytearray(base)
        for _ in range(rng.randint(1, 6)):
            at = rng.randrange(len(payload))
            match rng.randrange(3):
                case 0:
                    payload[at] = rng.randrange(256)
                case 1:
                    del payload[at]
                case 2:
                    payload[at:at] = rng.randbytes(rng.randint(1, 9))
        raw(stack, bytes(payload), timeout=1)
    assert running(stack)
    assert stack.ready()


def test_readiness_follows_the_database(stack: Stack):
    docker("stop", "-t", "2", stack.db)
    started = time.monotonic()
    assert httpx.get(f"{stack.url}/health/ready", timeout=10).status_code == 503
    assert time.monotonic() - started < 8
    assert httpx.get(f"{stack.url}/health/live").status_code == 200
    docker("start", stack.db)
    eventually(stack.ready)


def test_overload_is_shed_while_liveness_keeps_answering(stack: Stack):
    statuses: list[int] = []

    def request():
        connection = http.client.HTTPConnection(stack.url.removeprefix("http://"), timeout=20)
        connection.request("GET", "/health/ready")
        statuses.append(connection.getresponse().status)
        connection.close()

    # A frozen database accepts connections but never answers, so every worker stays busy.
    docker("pause", stack.db)
    threads = [threading.Thread(target=request) for _ in range(100)]
    for thread in threads:
        thread.start()
    # Eight workers admit 64 requests. The other 36 must be refused at once, not queued.
    eventually(lambda: len(statuses) >= 36, seconds=4)
    assert statuses == [503] * 36
    started = time.monotonic()
    assert httpx.get(f"{stack.url}/health/live", timeout=5).status_code == 200
    assert time.monotonic() - started < 1
    docker("unpause", stack.db)
    for thread in threads:
        thread.join(30)
    assert len(statuses) == 100
    assert set(statuses) <= {200, 503, 504}
    eventually(stack.ready)


def test_frozen_database_does_not_hold_a_request_forever(stack: Stack):
    docker("pause", stack.db)
    started = time.monotonic()
    assert httpx.get(f"{stack.url}/health/ready", timeout=15).status_code in {503, 504}
    assert time.monotonic() - started < 8
    docker("unpause", stack.db)
    eventually(stack.ready)


def test_stops_cleanly_on_sigterm(stack: Stack):
    docker("stop", "-t", "10", stack.api)
    assert docker("inspect", "-f", "{{.State.ExitCode}}", stack.api) == "0"
    assert json.loads(stack.logs().splitlines()[-1])["msg"] == "stopped"


@pytest.mark.parametrize("missing", ["DB_HOST", "DB_PASSWORD_FILE"])
def test_refuses_to_start_without_settings(missing: str):
    env = {"DB_HOST": "x", "DB_USER": "x", "DB_NAME": "x", "DB_PASSWORD_FILE": "/etc/passwd"}
    env.pop(missing)
    flags = [flag for key, value in env.items() for flag in ("-e", f"{key}={value}")]
    result = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", *flags, "blood-customer-rag/api"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert missing in result.stderr


def test_image_has_no_shell_and_does_not_run_as_root():
    assert docker("image", "inspect", "-f", "{{.Config.User}}", "blood-customer-rag/api") == "65532:65532"
    shell = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", "--entrypoint", "/bin/sh", "blood-customer-rag/api", "-c", "true"],
        capture_output=True, timeout=30,
    )  # fmt: skip
    assert shell.returncode == 127
