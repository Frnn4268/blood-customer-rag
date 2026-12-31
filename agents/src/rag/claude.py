"""The only place that talks to Claude. Every call is limited, priced and recorded."""

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

import anthropic
from anthropic.types.beta import BetaMessage
from opentelemetry.trace import Span, SpanKind
from pydantic import BaseModel, ValidationError

from rag import telemetry

WRITER = "claude-opus-5-6"
JUDGE = "claude-sonnet-5-6"
ROUTER = "claude-haiku-5-5"

# US dollars per million tokens: input, output, cache read, cache write.
_PRICES = {
    "claude-opus-5-6": ("4", "20", "0.20", "5"),
    "claude-sonnet-5-6": ("2", "10", "0.10", "2.50"),
    "claude-haiku-5-5": ("0.10", "0.50", "0.01", "0.125"),
}
# A refused request can be answered by a model that is not listed. Its cost is then an upper estimate.
_UNKNOWN_MODEL = ("10", "50", "1", "12.50")


class Unavailable(Exception):
    """Claude could not be reached or refused the request itself. The question may be fine."""


class Declined(Exception):
    """Claude answered, but refused to help or gave unusable output."""


class BudgetExceeded(Exception):
    """This question has used all the calls, money or time it may use."""


@dataclass(frozen=True)
class Call:
    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal
    milliseconds: int
    outcome: str


@dataclass
class Budget:
    """Limits for one question. A loop that never ends would otherwise cost money without end."""

    calls: int = 16
    usd: Decimal = Decimal("0.50")
    seconds: float = 150
    spent: Decimal = Decimal(0)
    used: int = 0
    started: float = field(default_factory=time.monotonic)
    # The judges work at the same time.
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self) -> float:
        """Reserves one call and returns the seconds that are left for it."""
        left = self.seconds - (time.monotonic() - self.started)
        with self._lock:
            if self.used >= self.calls or self.spent >= self.usd or left <= 1:
                raise BudgetExceeded
            self.used += 1
        return left

    def pay(self, cost: Decimal) -> None:
        with self._lock:
            self.spent += cost


def _cost(model: str, usage: object) -> Decimal:
    tokens = (
        usage.input_tokens,
        usage.output_tokens,
        usage.cache_read_input_tokens or 0,
        usage.cache_creation_input_tokens or 0,
    )
    prices = _PRICES.get(model, _UNKNOWN_MODEL)
    return sum((Decimal(price) * count for price, count in zip(prices, tokens, strict=True)), Decimal(0)) / 1_000_000


class Claude:
    """`record` receives every call, including failed ones that still cost money."""

    def __init__(self, client: anthropic.Anthropic, budget: Budget, record: Callable[[Call], None]):
        self._client = client
        self.budget = budget
        self._record = record

    def _send(self, agent: str, model: str, system: str, content: Sequence[dict], **options: object) -> BetaMessage:
        with telemetry.tracer.start_as_current_span(f"chat {agent}", kind=SpanKind.CLIENT) as span:
            return self._measured(span, agent, model, system, content, **options)

    def _measured(
        self, span: Span, agent: str, model: str, system: str, content: Sequence[dict], **options: object
    ) -> BetaMessage:
        left = self.budget.take()
        started = time.monotonic()
        try:
            # The SDK has its own tracing. An environment variable can make it include every text, and it sends our
            # trace to Anthropic, so it stays off.
            client = self._client.with_options(timeout=min(left, 60), max_retries=1, open_telemetry=False)
            message = client.beta.messages.create(
                model=model,
                # Not marked for caching: Claude caches from 512 tokens, and these texts are shorter.
                system=system,
                messages=[{"role": "user", "content": list(content)}],
                **options,
            )
        except anthropic.APIError as error:
            # Includes 400 and 404: they mean a wrong setup, not a question without an answer. The message
            # can repeat parts of the request, so only the kind of error is kept.
            raise Unavailable(f"{agent}: {type(error).__name__}") from error
        attempts = [a for a in message.usage.iterations or [] if getattr(a, "model", None)]
        cost = sum((_cost(a.model, a) for a in attempts), Decimal(0)) or _cost(message.model, message.usage)
        self.budget.pay(cost)
        call = Call(
            agent=agent,
            model=message.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            cache_read_tokens=message.usage.cache_read_input_tokens or 0,
            cache_write_tokens=message.usage.cache_creation_input_tokens or 0,
            cost_usd=cost,
            milliseconds=round((time.monotonic() - started) * 1000),
            outcome=message.stop_reason or "unknown",
        )
        self._record(call)
        telemetry.called(span, call)
        if message.stop_reason != "end_turn":
            raise Declined(f"{agent}: stopped because of {message.stop_reason}")
        return message

    def decide[T: BaseModel](
        self, agent: str, model: str, system: str, content: Sequence[dict], shape: type[T], effort: str = "low"
    ) -> T:
        """Asks for an answer with a fixed shape. An answer with any other shape is refused."""
        schema = anthropic.transform_schema(shape)
        message = self._send(
            agent, model, system, content, max_tokens=4000,
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )  # fmt: skip
        text = next((block.text for block in reversed(message.content) if block.type == "text"), "")
        try:
            return shape.model_validate_json(text)
        except ValidationError as error:
            raise Declined(f"{agent}: the answer did not have the right shape") from error

    def write(self, agent: str, system: str, content: Sequence[dict]) -> BetaMessage:
        """Asks for text with citations. If the model refuses, Anthropic tries another one in the same call."""
        return self._send(
            agent, WRITER, system, content, max_tokens=8000, output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )  # fmt: skip
