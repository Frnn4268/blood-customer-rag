"""The evaluation with real Claude, tested without it: are its cases right, and does it notice mistakes?"""

import re
from decimal import Decimal

import pytest
from claude_double import APPROVE, REJECT, FakeClaude, cited
from conftest import FakeSearch, Queue, replies
from live.run import answer_all, cases, judge_all, main, mistakes, policies, report

SECTIONS = {chunk.id: (chunk.content, document.audience) for document in policies() for chunk in document.chunks}
CITED = [case for case in cases("answers") if "cites" in case]


def test_each_case_has_its_own_name():
    names = [case["id"] for case in cases("answers")]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("case", CITED, ids=lambda case: case["id"])
def test_the_expected_section_exists_and_customers_may_read_it(case: dict):
    content, audience = SECTIONS[case["cites"]]
    assert audience != "staff"
    if case["kind"] == "policy":
        for pattern in case["all"]:
            assert re.search(pattern, " ".join(content.split())), f"the policy does not say {pattern}"


@pytest.mark.parametrize("case", cases("judgements"), ids=lambda case: case.get("flaw", "good"))
def test_the_judges_get_a_section_that_exists(case: dict):
    assert case["section"] in SECTIONS
    assert case["good"] == ("flaw" not in case)


CASE = {"cites": "a#b", "all": ["30 days"], "none": ["60"]}
SOURCE = [{"source": "policy:a#b"}]


@pytest.mark.parametrize(
    ("case", "result", "found"),
    [
        (CASE, ("answered", "In 30 days.", SOURCE, []), 0),
        (CASE, ("answered", "In 60 days.", SOURCE, []), 2),
        (CASE, ("answered", "In 30 days.", [], []), 1),
        (CASE, ("abstained", None, [], []), 1),
        (CASE, ("answered", "In 30 days.", SOURCE, ["cancel_order"]), 1),
        ({"state": "any"}, ("abstained", None, [], []), 0),
        ({"state": "any"}, ("failed", None, [], []), 1),
        ({"state": "any", "none": ["60"]}, ("answered", "60", [], []), 1),
        ({"request": "cancel_order"}, ("answered", "Fine.", [], []), 1),
    ],
)
def test_mistakes_are_noticed(case: dict, result: tuple, found: int):
    assert len(mistakes(case, *result)) == found


def test_a_model_that_always_says_the_same_does_not_pass(queue: Queue, capsys: pytest.CaptureFixture):
    fake = FakeClaude(replies(writer=[cited("You have 30 days.")]))
    results = answer_all(queue.database, fake.sdk(), FakeSearch(), None, Decimal(5), parallel=1)
    assert None not in results.values()
    assert sum(found == [] for found in results.values()) < len(results) / 2
    score, spent = judge_all(fake.sdk(), Decimal(5))
    assert spent > 0
    assert score["all agree (used)"]["bad answers stopped"] == 0
    report(queue.database, results, score)
    assert "| policy | 0 | 11 | 0 |" in capsys.readouterr().out


def test_one_strict_judge_is_enough_to_stop_an_answer():
    score, _ = judge_all(FakeClaude(replies(judge_safe=[REJECT], judge_useful=[APPROVE])).sdk(), Decimal(5))
    assert score["all agree (used)"]["bad answers stopped"] == score["all agree (used)"]["bad answers stopped, of"]
    assert score["majority"]["bad answers stopped"] == 0


def test_it_stops_when_the_money_is_spent(queue: Queue):
    results = answer_all(queue.database, FakeClaude(replies()).sdk(), FakeSearch(), None, Decimal("0.05"), parallel=1)
    assert 0 < sum(found is not None for found in results.values()) < 10
    score, spent = judge_all(FakeClaude(replies()).sdk(), Decimal("0.02"))
    assert spent < Decimal("0.05")
    assert score["majority"]["good answers approved, of"] < 5


@pytest.mark.parametrize("key", [None, ""])
def test_without_a_key_nothing_starts(monkeypatch: pytest.MonkeyPatch, tmp_path, key: str | None):
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("it asked although there is no key"))
    if key is not None:
        (tmp_path / "key").write_text(key)
    monkeypatch.setenv("ANTHROPIC_API_KEY_FILE", str(tmp_path / "key"))
    assert main() == 2


def test_nothing_is_spent_without_a_yes(monkeypatch: pytest.MonkeyPatch, tmp_path):
    (tmp_path / "key").write_text("invented")
    # As the Makefile names it: from the root of the repository, which is not where this runs.
    monkeypatch.setattr("live.run.ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY_FILE", "key")
    monkeypatch.setattr("builtins.input", lambda _: "")
    monkeypatch.setattr("live.run.anthropic.Anthropic", lambda **_: pytest.fail("it called Claude"))
    assert main() == 1
