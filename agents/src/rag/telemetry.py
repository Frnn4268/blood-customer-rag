"""Sends traces and metrics of the agent service. Never the text of a question, an answer or a document.

Without `OTEL_EXPORTER_OTLP_ENDPOINT`, nothing is sent and every call here does nothing.
"""

import os
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from opentelemetry import context, metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import NonRecordingSpan, Span, SpanContext, SpanKind, StatusCode, TraceFlags

if TYPE_CHECKING:
    from rag.claude import Call

_SECONDS = (0.5, 1, 2, 5, 10, 20, 30, 45, 60, 90, 120, 150, 300)

tracer = trace.get_tracer("rag")
_meter = metrics.get_meter("rag")
_questions = _meter.create_counter("rag.questions", description="Finished questions")
_waited = _meter.create_histogram("rag.question.wait", "s", "From the question until an agent took it")
_answered = _meter.create_histogram("rag.question.duration", "s", "From taking the question until its result")
_tokens = _meter.create_counter("rag.tokens", description="Tokens used, by kind")
_cost = _meter.create_counter("rag.cost", description="US dollars spent on Claude")
_calls = _meter.create_histogram("rag.call.duration", "s", "Calls to Claude")


def start(taking_questions: Callable[[], bool]) -> Callable[[], None]:
    """Returns a function that sends what is left."""

    def ready(_: CallbackOptions) -> Iterable[Observation]:
        return [Observation(int(taking_questions()))]

    _meter.create_observable_gauge("rag.taking_questions", [ready], description="1 while questions are answered")
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return lambda: None
    resource = Resource.create({"service.name": "agents"})
    traces = TracerProvider(resource=resource)
    traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(traces)
    in_seconds = View(instrument_unit="s", aggregation=ExplicitBucketHistogramAggregation(_SECONDS))
    readings = MeterProvider([PeriodicExportingMetricReader(OTLPMetricExporter())], resource, views=[in_seconds])
    metrics.set_meter_provider(readings)

    def stop() -> None:
        traces.shutdown()
        readings.shutdown()

    return stop


@contextmanager
def continuing(trace_id: str | None, span_id: str | None, name: str) -> Iterator[Span]:
    """Continues the trace of the request that asked the question."""
    parent = None
    if trace_id and span_id:
        asked = SpanContext(int(trace_id, 16), int(span_id, 16), is_remote=True, trace_flags=TraceFlags(1))
        parent = trace.set_span_in_context(NonRecordingSpan(asked), context.Context())
    with tracer.start_as_current_span(name, parent, SpanKind.CONSUMER) as span:
        yield span


def called(span: Span, call: "Call") -> None:
    """Records one call to Claude. The names of the attributes follow OpenTelemetry's rules for generative AI."""
    tokens = {
        "input": call.input_tokens, "output": call.output_tokens,
        "cache_read": call.cache_read_tokens, "cache_write": call.cache_write_tokens,
    }  # fmt: skip
    span.set_attributes({
        "gen_ai.operation.name": "chat", "gen_ai.provider.name": "anthropic", "gen_ai.response.model": call.model,
        "gen_ai.usage.input_tokens": call.input_tokens, "gen_ai.usage.output_tokens": call.output_tokens,
        "rag.agent": call.agent, "rag.outcome": call.outcome, "rag.cost_usd": float(call.cost_usd),
    })  # fmt: skip
    for kind, count in tokens.items():
        if count:
            _tokens.add(count, {"model": call.model, "kind": kind})
    _cost.add(float(call.cost_usd), {"model": call.model, "agent": call.agent})
    _calls.record(call.milliseconds / 1000, {"model": call.model, "agent": call.agent, "outcome": call.outcome})


def finished(span: Span, state: str, reason: str, waited: float, seconds: float) -> None:
    span.set_attributes({"rag.state": state, "rag.reason": reason})
    if state == "failed":
        span.set_status(StatusCode.ERROR, reason)
    _questions.add(1, {"state": state, "reason": reason})
    _waited.record(waited)
    _answered.record(seconds, {"state": state})
