"""The team of agents that answers one question, as a LangGraph graph.

No agent has tools. Models only choose searches, write text and judge it. All reading is done here, with
fixed queries that run as the caller, so an agent that obeys an attacker still reaches nothing new.
"""

import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from contextvars import copy_context
from dataclasses import dataclass, replace
from html import escape
from typing import Literal, Protocol, TypedDict

import psycopg
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict

from rag import prompts
from rag.checks import Citation, Draft, inspect
from rag.claude import JUDGE, ROUTER, BudgetExceeded, Claude, Declined
from rag.evidence import Evidence, bought_products, from_passage, open_orders, order_details, recent_orders
from rag.search import Passage

MAX_ROUNDS = 3
MAX_REPAIRS = 2


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: Literal["policy", "orders", "both", "products", "other"]
    searches: list[str]
    products: list[str]
    orders: list[str]
    request: Literal["none", "cancel_order", "return_order"]


class Grade(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sufficient: bool
    searches: list[str]


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Written before the decision, so the decision follows from it.
    reason: str
    approved: bool


@dataclass(frozen=True)
class Question:
    text: str
    # The customer whose orders may be used. Comes from the token or from a checked assignment.
    customer_id: int | None
    # Earlier questions of the same person about the same customer, with their answers.
    earlier: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Outcome:
    state: Literal["answered", "abstained"]
    text: str = ""
    citations: tuple[Citation, ...] = ()
    # For the log and the dashboards. Never shown to the customer.
    reason: str = ""
    # What a person should decide: a kind of request and the orders it is about.
    request: str = "none"
    orders: tuple[str, ...] = ()


class Finder(Protocol):
    def find(self, cursor: psycopg.Cursor, question: str, limit: int = 5) -> list[Passage]: ...


class Related(Protocol):
    def named(self, text: str) -> list[str]: ...
    def bought_with(self, codes: list[str], already: list[str], *, private: bool) -> list[Evidence]: ...


class _State(TypedDict, total=False):
    route: Route
    searches: list[str]
    evidence: list[Evidence]
    grade: Grade
    rounds: int
    repairs: int
    complaints: list[str]
    requested: list[str]
    draft: Draft
    outcome: Outcome


def _data(label: str, text: str) -> dict:
    """Names the block. Text inside it cannot end it early."""
    return {"type": "text", "text": f"<{label}>\n{escape(text, quote=False)}\n</{label}>"}


def _asked(question: Question) -> list[dict]:
    earlier = "\n\n".join(f"Question: {asked}\nAnswer: {answer}" for asked, answer in question.earlier)
    return [*([_data("earlier_conversation", earlier)] if earlier else []), _data("question", question.text)]


def _clean(searches: list[str]) -> list[str]:
    return [search.strip()[:200] for search in searches if search.strip()][:3]


class Team:
    def __init__(
        self,
        claude: Claude,
        search: Finder,
        products: Related,
        reading: Callable[[], AbstractContextManager[psycopg.Cursor]],
        *,
        jury: Literal["always", "doubts"] = "always",
    ):
        """`reading` opens a transaction in which PostgreSQL shows only what the caller may see."""
        self._claude = claude
        self._search = search
        self._products = products
        self._reading = reading
        self._jury = jury

    def answer(self, question: Question) -> Outcome:
        state: _State = {"evidence": [], "requested": [], "complaints": [], "rounds": 0, "repairs": 0}
        try:
            for state in self._graph(question).stream(state, stream_mode="values"):  # noqa: B007, B020
                pass
            outcome = state["outcome"]
        except BudgetExceeded:
            outcome = Outcome("abstained", reason="budget")
        except Declined as declined:
            outcome = Outcome("abstained", reason=str(declined))
        # A request reaches a person even when no answer was good enough.
        if not state["requested"]:
            return outcome
        return replace(outcome, request=state["route"].request, orders=tuple(state["requested"]))

    def _graph(self, question: Question):
        graph = StateGraph(_State)
        graph.add_node("route", lambda _: self._route(question))
        graph.add_node("read_orders", lambda state: self._read_orders(question, state))
        graph.add_node("read_products", lambda state: self._read_products(question, state))
        graph.add_node("search", self._find)
        graph.add_node("grade", lambda state: self._grade(question, state))
        graph.add_node("write", lambda state: self._write(question, state))
        graph.add_node("judge", lambda state: self._judge(question, state))
        graph.add_node("abstain", lambda state: {"outcome": self._abstention(state)})
        graph.add_node("deliver", lambda s: {"outcome": Outcome("answered", s["draft"].text, s["draft"].citations)})

        graph.add_edge(START, "route")
        graph.add_conditional_edges("route", self._after_route, ["read_orders", "read_products", "search", "abstain"])
        graph.add_conditional_edges("read_orders", self._after_orders, ["search", "write", "abstain"])
        graph.add_conditional_edges("read_products", lambda s: "write" if s["evidence"] else "abstain")
        graph.add_edge("search", "grade")
        graph.add_conditional_edges("grade", self._after_grade, ["search", "write", "abstain"])
        graph.add_conditional_edges("write", self._after_write, ["write", "judge", "deliver", "abstain"])
        graph.add_conditional_edges("judge", self._after_judge, ["write", "deliver", "abstain"])
        graph.add_edge("abstain", END)
        graph.add_edge("deliver", END)
        return graph.compile()

    # Finding evidence

    def _route(self, question: Question) -> _State:
        route = self._claude.decide("router", ROUTER, prompts.ROUTER, _asked(question), Route)
        return {"route": route, "searches": _clean(route.searches) or [question.text[:200]]}

    def _after_route(self, state: _State) -> str:
        if state["route"].request != "none":
            return "read_orders"
        return {"policy": "search", "products": "read_products", "other": "abstain"}.get(
            state["route"].topic, "read_orders"
        )

    def _read_orders(self, question: Question, state: _State) -> _State:
        if question.customer_id is None:
            return {}
        with self._reading() as cursor:
            route = state["route"]
            named = order_details(cursor, question.customer_id, route.orders)
            # Only orders that the person wrote down, so a model cannot pick another one.
            words = " ".join([question.text, *(asked for asked, _ in question.earlier)])
            written = set(re.findall(r"[A-Za-z0-9]+", words)) & set(route.orders)
            requested = [] if route.request == "none" else open_orders(cursor, question.customer_id, sorted(written))
            return {"evidence": named or recent_orders(cursor, question.customer_id), "requested": requested}

    def _read_products(self, question: Question, state: _State) -> _State:
        """Products that go with the ones in the question, or else with the customer's newest order."""
        named = [code for name in state["route"].products[:3] for code in self._products.named(name)[:1]]
        if named:
            return {"evidence": self._products.bought_with(named, named, private=False)}
        if question.customer_id is None:
            return {}
        with self._reading() as cursor:
            newest, every = bought_products(cursor, question.customer_id)
        return {"evidence": self._products.bought_with(newest, every, private=True) if newest else []}

    def _after_orders(self, state: _State) -> str:
        if state["route"].topic == "both":
            return "search"
        return "write" if state["evidence"] else "abstain"

    def _find(self, state: _State) -> _State:
        known = {item.id: item for item in state["evidence"]}
        with self._reading() as cursor:
            for search in state["searches"]:
                for passage in self._search.find(cursor, search):
                    item = from_passage(passage)
                    known.setdefault(item.id, item)
        # A round that finds nothing new ends the loop.
        grew = len(known) > len(state["evidence"])
        return {"evidence": list(known.values()), "rounds": state["rounds"] + 1 if grew else MAX_ROUNDS}

    def _grade(self, question: Question, state: _State) -> _State:
        content = [_data("passages", self._as_text(state["evidence"])), *_asked(question)]
        grade = self._claude.decide("grader", ROUTER, prompts.GRADER, content, Grade)
        return {"grade": grade, "searches": _clean(grade.searches)}

    def _after_grade(self, state: _State) -> str:
        if state["evidence"] and state["grade"].sufficient:
            return "write"
        return "search" if state["searches"] and state["rounds"] < MAX_ROUNDS else "abstain"

    # Writing and judging

    def _write(self, question: Question, state: _State) -> _State:
        content = [item.block() for item in state["evidence"]]
        if state["complaints"]:
            content.append(_data("earlier_draft", state["draft"].text))
            content.append(_data("problems_to_fix", "\n".join(state["complaints"])))
        content += _asked(question)
        draft = inspect(self._claude.write("writer", prompts.WRITER, content), state["evidence"])
        repairs = state["repairs"] + bool(state["complaints"])
        complaints = [f"The draft {problem}." for problem in draft.problems]
        return {"draft": draft, "repairs": repairs, "complaints": complaints}

    def _after_write(self, state: _State) -> str:
        if state["draft"].problems:
            return "write" if state["repairs"] < MAX_REPAIRS else "abstain"
        private = any(item.private for item in state["evidence"])
        return "judge" if self._jury == "always" or private or state["draft"].doubts else "deliver"

    def _judge(self, question: Question, state: _State) -> _State:
        verdicts = self.review(question, state["evidence"], state["draft"])
        # Every judge must agree. A majority could outvote the only one that noticed the problem.
        return {"complaints": [verdict.reason for verdict in verdicts.values() if not verdict.approved]}

    def review(self, question: Question, evidence: list[Evidence], draft: Draft) -> dict[str, Verdict]:
        """What each judge thinks of the draft."""
        cited = {citation.source for citation in draft.citations}
        content = [
            _data("evidence", self._as_text(evidence)),
            *_asked(question),
            _data("answer", draft.text),
            _data("notes", f"Cited: {', '.join(sorted(cited))}. Doubts: {'; '.join(draft.doubts) or 'none'}."),
        ]

        def ask(name: str) -> Verdict:
            try:
                return self._claude.decide(f"judge-{name}", JUDGE, prompts.JUDGES[name], content, Verdict)
            except Declined:
                # A judge that cannot decide does not approve.
                return Verdict(reason="The review could not be completed.", approved=False)

        with ThreadPoolExecutor(len(prompts.JUDGES)) as pool:
            # Each thread gets a copy of the context, so that its call belongs to the same trace.
            contexts = [copy_context() for _ in prompts.JUDGES]
            verdicts = pool.map(lambda context, name: context.run(ask, name), contexts, prompts.JUDGES)
            return dict(zip(prompts.JUDGES, verdicts, strict=True))

    def _after_judge(self, state: _State) -> str:
        if not state["complaints"]:
            return "deliver"
        return "write" if state["repairs"] < MAX_REPAIRS else "abstain"

    def _abstention(self, state: _State) -> Outcome:
        if state["route"].topic == "other":
            return Outcome("abstained", reason="not about the shop")
        if state["complaints"]:
            return Outcome("abstained", reason="rejected: " + " ".join(state["complaints"])[:300])
        return Outcome("abstained", reason="not enough evidence")

    @staticmethod
    def _as_text(evidence: list[Evidence]) -> str:
        return "\n\n".join(f"[{item.id}] {item.title}\n" + "\n".join(item.lines) for item in evidence)
