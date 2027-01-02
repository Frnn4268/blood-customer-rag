"""A document from an editor to the knowledge base, through every layer and with the real document service."""

import pytest
from conftest import Edge
from containers import eventually
from test_permissions import CALLERS

DOCUMENT = {"name": "gift-cards", "content": "# Gift cards\n\n## Expiry\n\nValid for two years.\n"}


def test_a_document_needs_two_editors_and_can_be_withdrawn(edge: Edge, tokens: dict[str, str]):
    def post(path: str, body: object = None, caller: str = "kb_editor") -> object:
        return edge.http.post(path, json=body, headers={"authorization": f"Bearer {tokens[caller]}"})

    def has_state(state: str) -> bool:
        return edge.get(where, tokens["kb_editor"]).json()["state"] == state

    where = post("/v1/documents", DOCUMENT).headers["location"]
    eventually(lambda: has_state("pending"))
    assert post(f"{where}/decision", {"approve": True}).status_code == 403
    assert edge.sql("SELECT count(*) FROM kb.documents") == "0"
    assert post(f"{where}/decision", {"approve": True}, "second-editor").status_code == 200
    eventually(lambda: has_state("published"), 60)
    assert edge.sql("SELECT content FROM kb.chunks") == "Valid for two years."
    assert post(f"{where}/withdrawal").status_code == 204
    assert edge.sql("SELECT count(*) FROM kb.chunks") == "0"
    assert DOCUMENT["content"].splitlines()[-1] not in edge.compose("logs", "documents", "api", "gateway")


@pytest.mark.parametrize("path", ["", "/00000000-0000-4000-8000-000000000000/decision"])
def test_other_roles_cannot_send_or_decide(edge: Edge, tokens: dict[str, str], path: str):
    others = [caller for caller in CALLERS if caller != "kb_editor"]
    for caller in others:
        bearer = {"authorization": f"Bearer {tokens[caller]}"}
        assert edge.http.post(f"/v1/documents{path}", json=DOCUMENT, headers=bearer).status_code == 403


def test_the_largest_document_passes_the_gateway(edge: Edge, tokens: dict[str, str]):
    bearer = {"authorization": f"Bearer {tokens['kb_editor']}"}
    largest = DOCUMENT | {"name": "largest", "content": "a" * 40_000}
    assert edge.http.post("/v1/documents", json=largest, headers=bearer).status_code == 202
