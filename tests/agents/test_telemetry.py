"""What the agent service tells the outside about its work."""

import json
from collections.abc import Iterator

import httpx2
import pytest
from claude_double import FakeClaude
from conftest import Queue, replies
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

TRACE, SPAN = "a" * 32, "b" * 16


class Sent:
    def __init__(self) -> None:
        self.spans = InMemorySpanExporter()
        self.metrics = InMemoryMetricReader()

    def points(self, name: str) -> list:
        data = json.loads(self.metrics.get_metrics_data().to_json())
        found = [m for r in data["resource_metrics"] for s in r["scope_metrics"] for m in s["metrics"]]
        return [point for metric in found if metric["name"] == name for point in metric["data"]["data_points"]]


# OpenTelemetry accepts a provider only once in the life of a process.
_SENT = Sent()


@pytest.fixture(scope="module", autouse=True)
def providers() -> None:
    traces = TracerProvider()
    traces.add_span_processor(SimpleSpanProcessor(_SENT.spans))
    trace.set_tracer_provider(traces)
    metrics.set_meter_provider(MeterProvider([_SENT.metrics]))


@pytest.fixture
def sent() -> Iterator[Sent]:
    _SENT.spans.clear()
    return _SENT


def answer(queue: Queue, text: str = "How long do I have, PRIVATEWORD?", **changes: list) -> None:
    question = queue.ask(text)
    queue.database.admin(f"UPDATE chat.questions SET trace_id = '{TRACE}', span_id = '{SPAN}' WHERE id = '{question}'")
    with queue.connect() as connection:
        queue.worker(FakeClaude(replies(**changes))).step(connection)


def test_the_trace_of_the_request_continues_through_every_call(queue: Queue, sent: Sent):
    answer(queue)
    spans = {span.name: span for span in sent.spans.get_finished_spans()}
    root = spans.pop("answer question")
    assert f"{root.context.trace_id:032x}" == TRACE
    assert f"{root.parent.span_id:016x}" == SPAN
    assert set(spans) == {
        f"chat {agent}" for agent in ("router", "grader", "writer", "judge-faithful", "judge-useful", "judge-safe")
    }
    for span in spans.values():
        assert span.context.trace_id == root.context.trace_id
        assert span.parent.span_id == root.context.span_id, span.name
    assert spans["chat writer"].attributes["gen_ai.usage.output_tokens"] == 100


def test_a_failure_marks_the_trace(queue: Queue, sent: Sent):
    fake = FakeClaude(replies(), on_request=lambda _agent, _body: httpx2.Response(401, json={}))
    queue.ask()
    with queue.connect() as connection:
        queue.worker(fake).step(connection)
    root = next(span for span in sent.spans.get_finished_spans() if span.name == "answer question")
    assert root.status.status_code == StatusCode.ERROR


def test_money_and_tokens_match_the_ledger(queue: Queue, sent: Sent):
    before = sum(point["value"] for point in sent.points("rag.cost"))
    answer(queue)
    with queue.connect() as connection:
        ledger = connection.execute("SELECT sum(cost_usd)::float FROM chat.model_calls").fetchone()[0]
    assert sum(point["value"] for point in sent.points("rag.cost")) - before == pytest.approx(ledger)


def test_no_text_leaves_in_traces_or_metrics(queue: Queue, sent: Sent):
    answer(queue)
    answer(queue, writer=["refusal"])
    everything = "".join(span.to_json() for span in sent.spans.get_finished_spans())
    everything += sent.metrics.get_metrics_data().to_json()
    assert "answer question" in everything
    for private in ("PRIVATEWORD", "How long", "u1", "Return", "30 days"):
        assert private not in everything, private


def test_the_sdk_cannot_be_told_to_trace_texts(queue: Queue, sent: Sent, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE", "content")
    queue.ask("PRIVATEWORD")
    seen = []
    fake = FakeClaude(replies())
    usual = fake._handle
    fake._handle = lambda request: (seen.append(request.headers), usual(request))[1]
    with queue.connect() as connection:
        queue.worker(fake).step(connection)
    assert "PRIVATEWORD" not in "".join(span.to_json() for span in sent.spans.get_finished_spans())
    assert seen
    assert not any("traceparent" in headers for headers in seen)


def test_labels_of_metrics_have_few_values(queue: Queue, sent: Sent):
    """Each new value of a label is a new series, so nothing about a question may become one."""
    answer(queue, writer=["refusal"])
    labels = {key for name in ("rag.questions", "rag.tokens", "rag.cost", "rag.call.duration")
              for point in sent.points(name) for key in point["attributes"]}  # fmt: skip
    assert labels == {"state", "reason", "model", "kind", "agent", "outcome"}
