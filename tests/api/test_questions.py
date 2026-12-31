"""Asking and reading, through the running API. The agent service is replaced by rows in its tables."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import Stack
from test_contract import CHECKS, agents_are_working, schema  # noqa: F401

ANA = {"role": "customer", "subject": "ana", "customer_id": 1}
BETO = {"role": "customer", "subject": "beto", "customer_id": 2}
AGENT = {"role": "support", "subject": "agent-1"}  # Assigned to customers 1 and 3.
QUESTION = {"question": "How long do I have to return a lamp?"}


def test_a_question_is_stored_and_its_answer_can_be_read(service: Stack):
    accepted = service.ask(1, QUESTION, **ANA)
    assert (accepted.status_code, accepted.json()["state"]) == (202, "queued")
    where = accepted.headers["location"]
    assert where == f"/v1/questions/{accepted.json()['id']}"
    waiting = service.get(where, **ANA).json()
    assert (waiting["question"], waiting["customer_id"], waiting["state"]) == (QUESTION["question"], 1, "queued")
    assert (waiting["answer"], waiting["citations"], waiting["finished_at"]) == (None, [], None)

    citation = {"source": "policy:x", "title": 'Quotes " and ñ', "quote": "30 days\nor less"}
    service.database.admin(
        "UPDATE chat.questions SET state = 'answered', answer = '30 days.[1]', reason = 'internal',"
        f" finished_at = now(), citations = '[{json.dumps(citation)}]'"
    )
    case = schema["/v1/questions/{id}"]["GET"].Case(path_parameters={"id": accepted.json()["id"]})
    answered = service.get(where, **ANA)
    case.validate_response(answered, checks=CHECKS)
    assert (answered.json()["answer"], answered.json()["citations"]) == ("30 days.[1]", [citation])
    assert "internal" not in answered.text


@pytest.mark.parametrize("caller", [BETO, AGENT, ANA | {"subject": "other"}, {"role": "admin", "subject": "ana"}])
def test_only_the_person_who_asked_can_read_it(service: Stack, caller: dict):
    where = service.ask(1, QUESTION, **ANA).headers["location"]
    assert service.get(where, **caller).status_code == 404


@pytest.mark.parametrize(
    ("caller", "customer", "status"),
    [
        (ANA, 1, 202), (AGENT, 1, 202), (AGENT, 3, 202), (ANA, 2, 404), (AGENT, 2, 404), (ANA, 999, 404),
        ({"role": "analyst", "subject": "a", "customer_id": 1}, 1, 404), ({}, 1, 401),
    ],
)  # fmt: skip
def test_a_question_needs_a_customer_the_caller_may_see(service: Stack, caller: dict, customer: int, status: int):
    assert service.ask(customer, QUESTION, **caller).status_code == status


def test_a_customer_in_the_body_changes_nothing(service: Stack):
    where = service.ask(1, QUESTION | {"customer_id": 2, "subject": "beto", "state": "answered"}, **ANA)
    assert where.status_code in {202, 422}
    if where.status_code == 202:
        stored = service.get(where.headers["location"], **ANA).json()
        assert (stored["customer_id"], stored["state"]) == (1, "queued")


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"question": ""}, 400), ({"question": " \n\t"}, 400), ({"question": "x" * 1001}, 400),
        ({"question": "ñ" * 1000}, 202), ({"question": "a\0b"}, 400), ({"question": None}, 422), ({}, 422),
        (b"", 422), (b"{", 422), (b'{"question": "\xff"}', 422), ({"question": "x" * 9000}, 413),
        ({"question": "'; DROP TABLE chat.questions; --"}, 202),
    ],
)  # fmt: skip
def test_unusable_questions_are_refused(service: Stack, body: object, status: int):
    assert service.ask(1, body, **ANA).status_code == status


@pytest.mark.parametrize("identifier", ["1", "x" * 36, "-" * 36, "00000000-0000-0000-0000-00000000000g"])
def test_malformed_ids_are_refused_before_the_database(service: Stack, identifier: str):
    assert service.get(f"/v1/questions/{identifier}", **ANA).status_code == 400


def test_nothing_is_accepted_while_nobody_can_answer(service: Stack):
    service.database.admin("UPDATE chat.workers SET seen_at = now() - interval '31 seconds'")
    refused = service.ask(1, QUESTION, **ANA)
    assert (refused.status_code, refused.headers["retry-after"]) == (503, "60")


def test_one_person_cannot_fill_the_queue_even_with_simultaneous_requests(service: Stack):
    with ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(lambda _: service.ask(1, QUESTION, **ANA).status_code, range(8)))
    assert sorted(statuses) == [202] * 3 + [429] * 5
    assert service.ask(2, QUESTION, **BETO).status_code == 202


def test_there_is_a_limit_for_each_hour(service: Stack):
    service.database.admin(
        "SELECT set_config('app.subject', 'ana', false), set_config('app.role', 'customer', false);"
        " INSERT INTO chat.questions (customer_id, question, state, finished_at)"
        " SELECT 1, 'old', 'failed', now() FROM generate_series(1, 20)"
    )
    assert service.ask(1, QUESTION, **ANA).status_code == 429
    service.database.admin("UPDATE chat.questions SET created_at = now() - interval '61 minutes'")
    assert service.ask(1, QUESTION, **ANA).status_code == 202


def test_asking_and_being_refused_are_both_recorded(service: Stack):
    service.ask(1, QUESTION, **ANA)
    service.ask(2, QUESTION, **ANA)
    events = service.get("/v1/audit/events?limit=100", role="auditor", subject="x").json()["items"]
    asked = [(e["resource"], e["allowed"]) for e in events if e["action"] == "question.ask" and e["subject"] == "ana"]
    assert asked[:2] == [("customer:2", False), ("customer:1", True)]
    assert "lamp" not in service.logs()
