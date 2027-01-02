"""Can one question be followed from the gateway to the last call to Claude, without reading its text?"""

import json
from collections.abc import Callable

import httpx
import pytest
from containers import eventually
from environment import ROOT, Edge

TEXT = "Where is my PRIVATEWORD?"
AGENTS = ("router", "writer", "judge-faithful", "judge-useful", "judge-safe")
DASHBOARDS = sorted((ROOT / "observability" / "grafana" / "dashboards").glob("*.json"))


def read(grafana: httpx.Client, source: str, path: str, **query: str) -> dict:
    """Asks a store in the same way as a dashboard does, through Grafana."""
    found = grafana.get(f"/api/datasources/proxy/uid/{source}/{path}", params=query)
    return found.json() if found.status_code == 200 else {}


@pytest.fixture(scope="module")
def trace(ask: Callable[..., str]) -> str:
    return ask(TEXT)


def spans(grafana: httpx.Client, trace: str) -> dict[str, dict]:
    """The spans of a trace by service and name."""
    found = read(grafana, "traces", f"api/v2/traces/{trace}").get("trace", {})
    result = {}
    for resource in found.get("resourceSpans", []):
        labels = {a["key"]: a["value"].get("stringValue") for a in resource["resource"]["attributes"]}
        for scope in resource["scopeSpans"]:
            for span in scope["spans"]:
                result[f"{labels['service.name']}: {span['name']}"] = span
    return result


def logs(grafana: httpx.Client, query: str) -> list[tuple[dict, str]]:
    found = read(grafana, "logs", "loki/api/v1/query_range", query=query, limit="1000", since="30m")
    streams = found.get("data", {}).get("result", [])
    return [(stream["stream"], line) for stream in streams for _, line in stream["values"]]


def test_one_trace_goes_from_the_gateway_to_every_call(grafana: httpx.Client, trace: str):
    wanted = {"agents: answer question", *(f"agents: chat {agent}" for agent in AGENTS)}

    def complete() -> dict[str, dict] | None:
        found = spans(grafana, trace)
        return found if wanted <= found.keys() else None

    found = eventually(complete, 60)
    gateway = {span["spanId"] for name, span in found.items() if name.startswith("gateway: ")}
    assert found["agents: answer question"]["parentSpanId"] in gateway
    for agent in AGENTS:
        assert found[f"agents: chat {agent}"]["parentSpanId"] == found["agents: answer question"]["spanId"]


def test_the_logs_of_every_service_have_the_trace(grafana: httpx.Client, trace: str):
    def services() -> set[str] | None:
        found = {labels["service_name"] for labels, _ in logs(grafana, f'{{service_name=~".+"}} | trace_id="{trace}"')}
        return found if {"gateway", "api", "agents"} <= found else None

    assert eventually(services, 60) == {"gateway", "api", "agents"}


def test_the_audit_log_has_the_trace(edge: Edge, trace: str):
    actions = edge.sql(f"SELECT string_agg(action, ',' ORDER BY id) FROM audit.events WHERE trace_id = '{trace}'")
    assert actions == "question.ask,question.answer"


def test_a_client_cannot_choose_the_trace(ask: Callable[..., str]):
    chosen = "c" * 32
    assert ask("Is this mine?", traceparent=f"00-{chosen}-{'d' * 16}-01") != chosen


def test_no_text_of_a_question_or_an_answer_is_stored(edge: Edge, grafana: httpx.Client, trace: str):
    # A broken row makes PostgreSQL report an error that could repeat it. It has to be the row with the private word.
    broken = f"UPDATE chat.questions SET state = 'answered', answer = NULL WHERE trace_id = '{trace}'"
    edge.compose("exec", "-T", "db", "sh", "-c", f'psql -U postgres -d app -c "{broken}" || true')
    everything = eventually(lambda: logs(grafana, '{service_name="db"} |= "only_answers_have_text"'), 60)
    everything += logs(grafana, '{service_name=~".+"}')
    assert len(everything) > 10
    stored = json.dumps([everything, spans(grafana, trace)])
    for private in ("PRIVATEWORD", "This is your order", "ana@example.com", "not-a-real-key"):
        assert private not in stored, private


def panels() -> list:
    return [
        pytest.param(target["datasource"]["uid"], target["expr"], id=f"{panel['title']}-{target['refId']}")
        for file in DASHBOARDS
        for panel in json.loads(file.read_text())["panels"]
        for target in panel.get("targets", [])
    ]


@pytest.mark.usefixtures("trace")
@pytest.mark.parametrize(("source", "expression"), panels())
def test_every_panel_shows_something(grafana: httpx.Client, source: str, expression: str):
    query = expression.replace("$__rate_interval", "5m").replace("$__range", "15m")

    def shown() -> bool:
        if source == "logs":
            return read(grafana, "logs", "loki/api/v1/query_range", query=query, since="30m").get("status") == "success"
        return bool(read(grafana, "metrics", "api/v1/query", query=query).get("data", {}).get("result"))

    assert eventually(shown, 60)


@pytest.mark.usefixtures("trace")
def test_requests_are_counted_once(grafana: httpx.Client):
    """`upstream_rq_total` exists with and without a status code, so its sum is twice the real number."""

    def total(name: str) -> str | None:
        query = f'sum({name}{{envoy_cluster_name="api"}})'
        found = read(grafana, "metrics", "api/v1/query", query=query).get("data", {}).get("result")
        return found[0]["value"][1] if found else None

    completed = "envoy_cluster_upstream_rq_completed_total"
    assert eventually(lambda: (n := total(completed)) and n == total("envoy_cluster_upstream_rq_xx_total"), 60)


@pytest.mark.usefixtures("trace")
def test_the_metrics_of_the_alerts_exist(grafana: httpx.Client):
    """An alert about a metric with a wrong name would stay quiet for ever."""
    for name in (
        "envoy_cluster_upstream_rq_completed_total", "envoy_cluster_upstream_rq_xx_total", "rag_taking_questions",
        "rag_questions_total", "rag_question_wait_seconds_bucket", "rag_cost_total",
    ):  # fmt: skip
        eventually(lambda name=name: read(grafana, "metrics", "api/v1/query", query=name)["data"]["result"], 60)
    rules = read(grafana, "metrics", "api/v1/rules")["data"]["groups"]
    assert sum(len(group["rules"]) for group in rules) == 7


def test_an_alert_reaches_the_address_of_the_owner(edge: Edge, grafana: httpx.Client):
    """`make test-alerts` proves that the rules sound. This proves that somebody would hear them."""

    def connected() -> bool:
        found = read(grafana, "metrics", "api/v1/alertmanagers").get("data", {}).get("activeAlertmanagers", [])
        return [manager["url"] for manager in found] == ["http://alertmanager:9093/api/v2/alerts"]

    eventually(connected, 60)
    amtool = ("amtool", "--alertmanager.url=http://127.0.0.1:9093", "alert", "add")
    edge.compose("exec", "-T", "alertmanager", *amtool, "SpendingFast", "severity=warning")
    eventually(lambda: '"alertname":"SpendingFast"' in edge.compose("logs", "--no-log-prefix", "receiver"), 60)


def test_dashboards_are_loaded_and_need_a_login(grafana: httpx.Client):
    found = grafana.get("/api/search", params={"type": "dash-db"}).json()
    assert {board["title"] for board in found} == {json.loads(file.read_text())["title"] for file in DASHBOARDS}
    assert httpx.get(grafana.base_url.join("/api/search")).status_code == 401
