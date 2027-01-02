"""Sending, reviewing and withdrawing documents, through the running API."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import Stack
from test_contract import CHECKS, schema

EVE, RITA = {"role": "kb_editor", "subject": "eve"}, {"role": "kb_editor", "subject": "rita"}
DOCUMENT = {"name": "gift-cards", "content": '# Gift cards\n\n## Expiry\n\nValid for two years: "año".\n'}


@pytest.fixture(autouse=True)
def no_documents(service: Stack):
    yield
    service.database.admin("DELETE FROM kb.documents; DELETE FROM kb.uploads")


def send(service: Stack, **caller: str) -> str:
    return service.post("/v1/documents", DOCUMENT, **(caller or EVE)).json()["id"]


def inspected(service: Stack) -> str:
    """Sends a document, and passes the inspection as the other service does."""
    sent = send(service)
    with service.database.session("ingest") as connection:
        connection.execute(
            "UPDATE kb.uploads SET state = 'pending', title = 'Gift cards', audience = 'public', warnings = %s",
            (["contains a link or image"],),
        )
        connection.commit()
    return sent


def matches(path: str, method: str, response: object) -> None:
    parameters = {"path_parameters": {"id": "x"}} if "{id}" in path else {}
    schema[path][method].Case(**parameters).validate_response(response, checks=CHECKS)


def test_a_document_is_sent_listed_and_read(service: Stack):
    answer = service.post("/v1/documents", DOCUMENT, **EVE)
    matches("/v1/documents", "POST", answer)
    assert (answer.status_code, answer.json()["state"]) == (202, "inspecting")
    read = service.get(answer.headers["location"], **RITA)
    matches("/v1/documents/{id}", "GET", read)
    assert (read.json()["content"], read.json()["submitted_by"]) == (DOCUMENT["content"], "eve")
    listed = service.get("/v1/documents", **RITA)
    matches("/v1/documents", "GET", listed)
    assert [(item["name"], item["content"], item["warnings"]) for item in listed.json()["items"]] == [
        ("gift-cards", None, [])
    ]


def test_older_documents_are_on_the_next_pages(service: Stack):
    sent = [send(service) for _ in range(5)]
    pages, after = [], ""
    while page := service.get(f"/v1/documents?limit=2{after}", **RITA).json()["items"]:
        pages.append([item["id"] for item in page])
        after = f"&after={page[-1]['id']}"
    assert pages == [sent[:2:-1], sent[2:0:-1], sent[:1]]
    assert service.get("/v1/documents?after=x", **RITA).status_code == 400


@pytest.mark.parametrize("approve", [True, False])
def test_another_editor_decides_once(service: Stack, approve: bool):
    where = f"/v1/documents/{inspected(service)}/decision"
    assert service.post(where, {"approve": approve}, **EVE).status_code == 403
    decided = service.post(where, {"approve": approve}, **RITA)
    matches("/v1/documents/{id}/decision", "POST", decided)
    body = decided.json()
    assert (body["state"], body["decided_by"]) == ("approved" if approve else "rejected", "rita")
    assert body["warnings"] == ["contains a link or image"]
    assert service.post(where, {"approve": not approve}, **RITA).status_code == 409


def test_nothing_is_decided_before_the_inspection(service: Stack):
    assert service.post(f"/v1/documents/{send(service)}/decision", {"approve": True}, **RITA).status_code == 409


def test_simultaneous_decisions_leave_one(service: Stack):
    where = f"/v1/documents/{inspected(service)}/decision"
    with ThreadPoolExecutor(6) as pool:
        statuses = list(pool.map(lambda n: service.post(where, {"approve": n % 2 == 0}, **RITA).status_code, range(6)))
    assert sorted(statuses) == [200] + [409] * 5


def test_an_approved_document_is_withdrawn_by_one_person(service: Stack):
    where = f"/v1/documents/{inspected(service)}"
    assert service.post(f"{where}/withdrawal", b"", **EVE).status_code == 409
    service.post(f"{where}/decision", {"approve": True}, **RITA)
    withdrawn = service.post(f"{where}/withdrawal", b"", **EVE)
    matches("/v1/documents/{id}/withdrawal", "POST", withdrawn)
    assert withdrawn.status_code == 204
    assert service.get(where, **EVE).json()["state"] == "withdrawn"


@pytest.mark.parametrize("role", ["customer", "support", "analyst", "auditor", "admin"])
def test_other_roles_find_no_documents(service: Stack, role: str):
    """The gateway already refuses these roles. This is what happens if it did not."""
    where, caller = f"/v1/documents/{inspected(service)}", {"role": role, "subject": "rita", "customer_id": 1}
    assert service.post("/v1/documents", DOCUMENT, **caller).status_code == 403
    assert service.get("/v1/documents", **caller).json() == {"items": []}
    assert service.get(where, **caller).status_code == 404
    assert service.post(f"{where}/decision", {"approve": True}, **caller).status_code == 404
    assert service.post(f"{where}/withdrawal", b"", **caller).status_code == 404


@pytest.mark.parametrize(
    "changes",
    [{"name": ""}, {"name": "Gift"}, {"name": "../x"}, {"name": "a" * 81}, {"content": ""}, {"content": "a\0b"},
     {"content": "a" * 40_001}, {"content": "ñ" * 20_001}],
)  # fmt: skip
def test_unusable_documents_are_refused(service: Stack, changes: dict):
    assert service.post("/v1/documents", DOCUMENT | changes, **EVE).status_code == 400


def test_the_largest_document_fits_and_a_larger_body_does_not(service: Stack):
    assert service.post("/v1/documents", DOCUMENT | {"content": "ñ" * 20_000}, **EVE).status_code == 202
    refused = service.post("/v1/documents", DOCUMENT | {"content": "a" * 70_000}, **EVE)
    matches("/v1/documents", "POST", refused)
    assert refused.status_code == 413


def test_one_editor_cannot_send_without_end(service: Stack):
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda _: service.post("/v1/documents", DOCUMENT, **EVE), range(22)))
    assert sorted(answer.status_code for answer in answers) == [202] * 20 + [429] * 2
    assert service.post("/v1/documents", DOCUMENT, **RITA).status_code == 202


def test_documents_are_in_the_audit_log(service: Stack):
    sent = inspected(service)
    service.post(f"/v1/documents/{sent}/decision", {"approve": True}, **EVE)
    service.post(f"/v1/documents/{sent}/decision", {"approve": True}, **RITA)
    events = service.get("/v1/audit/events?limit=20", role="auditor", subject="x").json()["items"]
    found = [(e["action"], e["subject"], e["allowed"]) for e in events if e["resource"] == f"document:{sent}"]
    assert found == [
        ("document.decide", "rita", True),
        ("document.decide", "eve", False),
        ("document.send", "eve", True),
    ]
