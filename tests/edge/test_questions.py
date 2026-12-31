"""Questions through every layer, with the real agent service running without an Anthropic key."""

import json

import httpx
import pytest
from conftest import Edge
from containers import eventually
from test_permissions import CALLERS

QUESTION = {"question": "How long do I have to return a lamp?"}
# As in the matrix of test_permissions: 403 comes from OPA and 404 from PostgreSQL.
ASK = {
    1: {"customer-1": 202, "customer-2": 404, "support": 202},
    2: {"customer-1": 404, "customer-2": 202, "support": 404},
}


def ask(edge: Edge, token: str | None, customer: int = 1, **headers: str) -> httpx.Response:
    bearer = {"authorization": f"Bearer {token}"} if token else {}
    return edge.http.post(f"/v1/customers/{customer}/questions", json=QUESTION, headers=bearer | headers)


@pytest.fixture
def agents_with_a_key(edge: Edge):
    """Pretends that an agent service with a key reported for work."""
    edge.sql("INSERT INTO chat.workers VALUES ('test', now() + interval '1 hour')")
    yield
    edge.sql("TRUNCATE chat.requests, chat.workers, chat.questions, chat.model_calls")


def test_without_a_key_every_question_is_refused(edge: Edge, tokens: dict[str, str]):
    assert ask(edge, tokens["customer-1"]).status_code == 503
    assert eventually(lambda: "no Anthropic API key" in edge.compose("logs", "agents"))


@pytest.mark.usefixtures("agents_with_a_key")
@pytest.mark.parametrize("customer", ASK)
@pytest.mark.parametrize("caller", CALLERS)
def test_who_may_ask_about_whom(edge: Edge, tokens: dict[str, str], caller: str, customer: int):
    assert ask(edge, tokens[caller], customer).status_code == ASK[customer].get(caller, 403)


@pytest.mark.usefixtures("agents_with_a_key")
def test_only_the_person_who_asked_reads_the_answer(edge: Edge, tokens: dict[str, str]):
    where = ask(edge, tokens["customer-1"]).headers["location"]
    citation = json.dumps([{"source": "policy:x", "title": "Returns", "quote": "30 days"}])
    edge.sql(
        "UPDATE chat.questions SET state = 'answered', answer = '30 days.[1]', finished_at = now(),"
        f" citations = '{citation}'"
    )
    assert edge.get(where, tokens["customer-1"]).json()["answer"] == "30 days.[1]"
    statuses = {caller: edge.get(where, tokens[caller]).status_code for caller in CALLERS if caller != "customer-1"}
    assert statuses.pop("customer-2") == statuses.pop("support") == 404
    assert set(statuses.values()) == {403}


@pytest.mark.usefixtures("agents_with_a_key")
def test_nobody_asks_without_a_token_or_with_a_false_identity(edge: Edge, tokens: dict[str, str]):
    assert ask(edge, None).status_code == 401
    forged = {"x-auth-subject": "x", "x-auth-role": "customer", "x-auth-customer-id": "2"}
    assert ask(edge, None, 2, **forged).status_code == 401
    assert ask(edge, tokens["customer-1"], 2, **forged).status_code == 404


@pytest.mark.usefixtures("agents_with_a_key")
def test_only_support_cancels_an_order_and_only_through_a_request(edge: Edge, tokens: dict[str, str]):
    question = ask(edge, tokens["customer-1"]).json()["id"]
    edge.sql(
        "SELECT set_config('app.subject', 'someone', false);"
        " INSERT INTO chat.requests (question_id, kind, order_id, customer_id)"
        f" VALUES ('{question}', 'cancel_order', 'O1', 1)"
    )
    pending = edge.get("/v1/requests", tokens["support"]).json()["items"][0]
    assert (pending["order_id"], pending["question"]) == ("O1", QUESTION["question"])
    where = f"/v1/requests/{pending['id']}/decision"

    def decide(caller: str) -> int:
        headers = {"authorization": f"Bearer {tokens[caller]}"}
        return edge.http.post(where, json={"approve": True}, headers=headers).status_code

    assert {caller: decide(caller) for caller in CALLERS if caller != "support"} == {
        caller: 403 for caller in CALLERS if caller != "support"
    }
    assert not edge.get("/v1/orders/O1", tokens["customer-1"]).json()["cancelled"]
    assert decide("support") == 200
    assert edge.get("/v1/orders/O1", tokens["customer-1"]).json()["cancelled"]
    assert decide("support") == 409


CONNECT = """
import socket, sys
s = socket.create_connection(("egress", 3128), timeout=5)
s.sendall(f"{sys.argv[1]} HTTP/1.1\\r\\nHost: {sys.argv[2]}\\r\\n\\r\\n".encode())
print(s.recv(100).decode().split()[1])
"""


@pytest.mark.parametrize(
    ("request_line", "host"),
    [
        ("CONNECT example.com:443", "example.com:443"),
        ("CONNECT api.anthropic.com:80", "api.anthropic.com:80"),
        ("CONNECT api.anthropic.com.evil.example:443", "api.anthropic.com.evil.example:443"),
        ("CONNECT 1.1.1.1:443", "api.anthropic.com:443.evil.example"),
        ("GET http://example.com/", "example.com"),
        ("GET http://api.anthropic.com/", "api.anthropic.com"),
    ],
)
def test_the_agents_can_only_reach_anthropic(edge: Edge, request_line: str, host: str):
    answer = edge.compose("exec", "-T", "agents", "/usr/bin/python3", "-c", CONNECT, request_line, host)
    assert answer.strip() == "403"


@pytest.mark.parametrize(
    "address", ["db:5432", "graph:6379", "1.1.1.1:443", "gateway:8443", "api:8080", "identity:8080"]
)
def test_the_agents_reach_only_the_databases_directly(edge: Edge, address: str):
    host, port = address.split(":")
    script = f"""
import socket
try:
    socket.create_connection(({host!r}, {port}), timeout=3)
    print("connected")
except OSError:
    print("refused")
"""
    reached = edge.compose("exec", "-T", "agents", "/usr/bin/python3", "-c", script).strip()
    assert reached == ("connected" if host in {"db", "graph"} else "refused")
