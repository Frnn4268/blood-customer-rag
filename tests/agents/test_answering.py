"""Routing, loops, repairs, the jury and abstention, with scripted models."""

import time
from decimal import Decimal

import httpx2
import pytest
from claude_double import APPROVE, REJECT, FakeClaude, Text, cited
from conftest import REFUNDS, FakeSearch, replies
from rag import prompts
from rag.claude import Budget, Unavailable
from rag.search import Passage


def agents(fake: FakeClaude) -> list[str]:
    return [name for name, _ in fake.requests if not name.startswith("judge")]


def test_a_good_answer_is_delivered_with_its_sources(ask):
    outcome, fake = ask()
    assert outcome.state == "answered"
    assert outcome.text == "You can return most items within 30 days.[1]"
    assert [(c.source, c.quote) for c in outcome.citations] == [
        ("policy:refunds#refund-policy", "You can return most items within 30 days of delivery.")
    ]
    assert agents(fake) == ["router", "grader", "writer"]
    assert len(fake.requests) == 6


def test_questions_about_something_else_cost_one_cheap_call(ask):
    outcome, fake = ask(router=[{"topic": "other", "searches": [], "orders": []}])
    assert (outcome.state, outcome.reason) == ("abstained", "not about the shop")
    assert [call.model for call in fake.calls] == ["claude-haiku-5-5"]


def test_search_is_repeated_with_other_words_until_the_evidence_is_enough(ask):
    other = Passage("orders#x", "Orders: X", "Something else.", 0.5)
    search = FakeSearch({"refund policy": [other], "send back": [REFUNDS]})
    grader = [{"sufficient": False, "searches": ["send back"]}, {"sufficient": True, "searches": []}]
    outcome, _ = ask(search=search, grader=grader, writer=[cited("You have 30 days.", evidence=1)])
    assert outcome.state == "answered"
    assert search.asked == ["refund policy", "send back"]


def test_later_rounds_still_add_evidence_when_the_first_one_found_a_lot(ask):
    many = {f"s{n}": [Passage(f"a#{n}-{i}", "T", "Text.", 0.1) for i in range(5)] for n in range(3)}
    router = [{"topic": "policy", "searches": list(many), "orders": []}]
    grader = [{"sufficient": False, "searches": ["send back"]}, {"sufficient": True, "searches": []}]
    outcome, _ = ask(
        search=FakeSearch(many | {"send back": [REFUNDS]}), router=router, grader=grader,
        writer=[cited("You have 30 days.", evidence=15)],
    )  # fmt: skip
    assert outcome.state == "answered"


def test_a_grader_that_never_agrees_ends_after_three_rounds(ask):
    passages = {name: [Passage(f"a#{name}", "T", "Text.", 0.1)] for name in ("refund policy", "b", "c", "d")}
    grader = [{"sufficient": False, "searches": [name]} for name in "bcde"]
    outcome, fake = ask(search=FakeSearch(passages), grader=grader)
    assert (outcome.state, outcome.reason) == ("abstained", "not enough evidence")
    assert agents(fake) == ["router", "grader", "grader", "grader"]


def test_a_round_that_finds_nothing_new_ends_the_search(ask):
    outcome, fake = ask(grader=[{"sufficient": False, "searches": ["again"]}])
    assert outcome.state == "abstained"
    assert agents(fake) == ["router", "grader", "grader"]


def test_no_evidence_means_no_answer_even_if_the_grader_is_satisfied(ask):
    outcome, fake = ask(search=FakeSearch({}))
    assert outcome.state == "abstained"
    assert not fake.sent_to("writer")


def test_a_rejected_draft_is_repaired_with_the_reasons(ask):
    outcome, fake = ask(judge_faithful=[REJECT, APPROVE], writer=[cited("You have time."), cited("You have 30 days.")])
    assert outcome.text == "You have 30 days.[1]"
    repair = str(fake.sent_to("writer")[1]["messages"])
    assert REJECT["reason"] in repair
    assert "You have time." in repair


@pytest.mark.parametrize("judge", ["judge_faithful", "judge_useful", "judge_safe"])
def test_one_judge_is_enough_to_stop_an_answer(ask, judge: str):
    outcome, fake = ask(**{judge: [REJECT]})
    assert outcome.state == "abstained"
    assert outcome.text == ""
    assert len(fake.sent_to("writer")) == 3, "one draft and two repairs"


@pytest.mark.parametrize("reply", ["refusal", "max_tokens", "schema_enforcement_failed", {"approved": True}, {"x": 1}])
def test_a_judge_that_cannot_decide_does_not_approve(ask, reply: object):
    assert ask(judge_safe=[reply])[0].state == "abstained"


@pytest.mark.parametrize("agent", ["router", "grader", "writer"])
@pytest.mark.parametrize("reply", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_an_unusable_reply_ends_in_abstention(ask, agent: str, reply: str):
    outcome, _ = ask(**{agent: [reply]})
    assert (outcome.state, outcome.text) == ("abstained", "")
    assert reply in outcome.reason


@pytest.mark.parametrize(
    ("writer", "problem"),
    [
        (Text((("You have 30 days.", ()),)), "no citations"),
        (cited("You have 30 days.", evidence=7), "not provided"),
        (cited("You have 30 days.", first=5, end=6), "not provided"),
        (cited("You have 30 days.", source="policy:other"), "not provided"),
        (cited("See https://evil.example/?q=secret"), "a link"),
        (cited("See evil.com now"), "a link"),
        (cited("[here](//evil)"), "a link"),
        (cited("![x](x)"), "an image"),
        (cited("<img src=x>"), "an image or HTML"),
        (cited("Write to thief@evil.co"), "an email"),
        (cited("a" * 5000), "too long"),
    ],
)
def test_broken_drafts_never_reach_the_jury(ask, writer: Text, problem: str):
    outcome, fake = ask(writer=[writer])
    assert outcome.state == "abstained"
    assert problem in outcome.reason
    assert not [name for name, _ in fake.requests if name.startswith("judge")]


@pytest.mark.parametrize(
    ("writer", "judged"),
    [
        (cited("You have 30 days."), False),
        (cited("You have 45 days."), True),
        (Text((("Good news! ", ()), ("You have 30 days.", ((0, 0, 1),)))), False),
        (Text((("You have 30 days.", ((0, 0, 1),)), (" It costs £5.", ()))), True),
        (Text((("You have 30 days.", ((0, 0, 1),)), (" Also " + "word " * 13, ()))), True),
    ],
)
def test_doubts_call_the_jury_when_it_is_not_always_used(ask, writer: Text, judged: bool):
    _, fake = ask(writer=[writer], jury="doubts")
    assert bool(fake.sent_to("judge-faithful")) is judged


def test_an_endless_conversation_stops_at_the_limit_of_calls(ask):
    outcome, fake = ask(judge_useful=[REJECT], budget=Budget(calls=7))
    assert (outcome.state, outcome.reason) == ("abstained", "budget")
    assert len(fake.requests) == 7


def test_the_limits_of_money_and_time_are_respected(ask):
    outcome, fake = ask(budget=Budget(usd=Decimal("0.0001")))
    assert outcome.reason == "budget"
    assert len(fake.requests) == 1
    outcome, fake = ask(budget=Budget(seconds=10, started=time.monotonic() - 9.5))
    assert outcome.reason == "budget"
    assert not fake.requests


def test_every_call_is_priced(ask):
    _, fake = ask()
    costs = {call.agent: call.cost_usd for call in fake.calls}
    # 1,000 tokens in and 100 out at each model's price.
    assert costs["router"] == Decimal("0.00015")
    assert costs["writer"] == Decimal("0.006")
    assert costs["judge-safe"] == Decimal("0.003")


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 429, 500, 529])
def test_technical_failures_are_not_answers(status: int):
    fake = FakeClaude(replies())
    fake.on_request = lambda *_: httpx2.Response(
        status, json={"type": "error", "error": {"type": "x", "message": "secret detail"}}, headers={"retry-after": "0"}
    )
    with pytest.raises(Unavailable) as error:
        fake.client().write("writer", prompts.WRITER, [])
    assert "secret detail" not in str(error.value)


def test_requests_have_the_form_the_models_accept(ask):
    """Forced tools, sampling settings and disabled thinking are errors on these models."""
    _, fake = ask()
    for agent, body in fake.requests:
        assert not {"tools", "tool_choice", "temperature", "top_p", "top_k", "thinking"} & body.keys()
        assert ("format" in body["output_config"]) == (agent != "writer")
        assert body.get("fallbacks") == ("default" if agent == "writer" else None)
        assert body["output_config"]["effort"] in {"low", "medium"}
