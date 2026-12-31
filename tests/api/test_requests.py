"""Rating answers and deciding requests, through the running API."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import Stack
from test_contract import CHECKS, agents_are_working, schema  # noqa: F401
from test_questions import AGENT, ANA, BETO, QUESTION

ELSEWHERE = {"role": "support", "subject": "agent-2"}  # Assigned to customer 2.


@pytest.fixture
def question(service: Stack) -> str:
    service.database.admin("UPDATE app.orders SET cancelled = false")
    return service.ask(1, QUESTION, **ANA).json()["id"]


def request(service: Stack, question: str, kind: str = "cancel_order", by: str = "ana") -> str:
    """Stores a request as the agents do."""
    with service.database.session("agents", subject="ana", role="customer", customer_id=1) as connection:
        stored = connection.execute(
            "INSERT INTO chat.requests (question_id, kind, order_id, customer_id) VALUES (%s, %s, 'O1', 1)"
            " RETURNING id::text",
            (question, kind),
        ).fetchone()[0]
        connection.commit()
    if by != "ana":
        service.database.admin(
            "ALTER TABLE chat.requests DISABLE TRIGGER stamp;"
            f" UPDATE chat.requests SET requested_by = '{by}'; ALTER TABLE chat.requests ENABLE TRIGGER stamp"
        )
    return stored


def is_cancelled(service: Stack) -> bool:
    return service.get("/v1/orders/O1", **ANA).json()["cancelled"]


def test_requests_are_listed_for_the_customer_and_for_assigned_support(service: Stack, question: str):
    stored = request(service, question)
    listed = service.get("/v1/requests", **AGENT)
    schema["/v1/requests"]["GET"].Case().validate_response(listed, checks=CHECKS)
    assert [(r["id"], r["order_id"], r["question"], r["state"]) for r in listed.json()["items"]] == [
        (stored, "O1", QUESTION["question"], "pending")
    ]
    assert len(service.get("/v1/requests", **ANA).json()["items"]) == 1
    for other in (BETO, ELSEWHERE, {"role": "analyst", "subject": "a"}):
        assert service.get("/v1/requests", **other).json() == {"items": []}


@pytest.mark.parametrize(
    ("kind", "approve", "cancelled"),
    [("cancel_order", True, True), ("cancel_order", False, False), ("return_order", True, False)],
)
def test_only_an_approved_cancellation_changes_the_order(
    service: Stack, question: str, kind: str, approve: bool, cancelled: bool
):
    where = f"/v1/requests/{request(service, question, kind)}/decision"
    decided = service.post(where, {"approve": approve}, **AGENT)
    case = schema["/v1/requests/{id}/decision"]["POST"].Case(path_parameters={"id": "x"}, body={"approve": approve})
    case.validate_response(decided, checks=CHECKS)
    assert (decided.status_code, decided.json()["state"]) == (200, "approved" if approve else "rejected")
    assert is_cancelled(service) is cancelled
    assert service.post(where, {"approve": not approve}, **AGENT).status_code == 409
    assert is_cancelled(service) is cancelled


@pytest.mark.parametrize(
    ("caller", "status"),
    [(ANA, 404), (BETO, 404), (ELSEWHERE, 404), ({"role": "admin", "subject": "r"}, 404), ({}, 401)],
)
def test_nobody_else_decides(service: Stack, question: str, caller: dict, status: int):
    """The gateway already refuses these roles. This is what happens if it did not."""
    answer = service.post(f"/v1/requests/{request(service, question)}/decision", {"approve": True}, **caller)
    assert answer.status_code == status
    assert not is_cancelled(service)


def test_support_cannot_approve_what_they_asked_for(service: Stack, question: str):
    where = f"/v1/requests/{request(service, question, by='agent-1')}/decision"
    assert service.post(where, {"approve": True}, **AGENT).status_code == 403
    assert not is_cancelled(service)


def test_simultaneous_decisions_leave_one(service: Stack, question: str):
    where = f"/v1/requests/{request(service, question)}/decision"
    with ThreadPoolExecutor(6) as pool:
        statuses = list(pool.map(lambda n: service.post(where, {"approve": n % 2 == 0}, **AGENT).status_code, range(6)))
    assert sorted(statuses) == [200] + [409] * 5


@pytest.mark.parametrize("body", [{}, {"approve": None}, {"approve": "yes"}, b""])
def test_an_unclear_decision_is_refused(service: Stack, question: str, body: object):
    where = f"/v1/requests/{request(service, question)}/decision"
    assert service.post(where, body, **AGENT).status_code == 422


def test_only_the_person_who_asked_rates_an_answer(service: Stack, question: str):
    where = f"/v1/questions/{question}/feedback"
    assert service.post(where, {"helpful": True}, **ANA).status_code == 404, "there is no answer yet"
    service.database.admin("UPDATE chat.questions SET state = 'answered', answer = 'Yes.', finished_at = now()")
    assert service.post(where, {"helpful": True}, **BETO).status_code == 404
    assert service.post(where, {"helpful": True}, **AGENT).status_code == 404
    assert service.post(where, {"helpful": True}, **ANA).status_code == 204
    assert service.post(where, {"helpful": False}, **ANA).status_code == 204
    with service.database.session("api", **ANA) as connection:
        assert connection.execute("SELECT helpful FROM chat.questions").fetchone() == (False,)


def test_decisions_are_in_the_audit_log(service: Stack, question: str):
    stored = request(service, question)
    service.post(f"/v1/requests/{stored}/decision", {"approve": True}, **ELSEWHERE)
    service.post(f"/v1/requests/{stored}/decision", {"approve": True}, **AGENT)
    events = service.get("/v1/audit/events?limit=20", role="auditor", subject="x").json()["items"]
    decided = [(e["subject"], e["allowed"]) for e in events if e["resource"] == f"request:{stored}"]
    assert decided == [("agent-1", True), ("agent-2", False)]
