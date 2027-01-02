"""The permission matrix with real tokens: every caller, route and owner, through every layer."""

import pytest
from conftest import Edge

CALLERS = [
    "customer-1", "customer-2", "support", "analyst", "kb_editor", "auditor", "admin", "no-role", "customer-without-id",
]  # fmt: skip
# Status per route. A caller that is missing gets 403 from OPA. 404 is a role that may use the
# route but not see that record, which PostgreSQL decides.
MATRIX = {
    "/v1/customers/1": {"customer-1": 200, "customer-2": 404, "support": 200},
    "/v1/customers/2": {"customer-1": 404, "customer-2": 200, "support": 404},
    "/v1/customers/1/orders": {"customer-1": 200, "customer-2": 404, "support": 200},
    "/v1/customers/2/orders": {"customer-1": 404, "customer-2": 200, "support": 404},
    "/v1/orders/O1": {"customer-1": 200, "customer-2": 404, "support": 200},
    "/v1/orders/O2": {"customer-1": 404, "customer-2": 200, "support": 404},
    "/v1/reports/sales-by-country": {"analyst": 200},
    "/v1/reports/usage": {"analyst": 200, "auditor": 200, "admin": 200},
    "/v1/documents": {"kb_editor": 200},
    "/v1/audit/events": {"auditor": 200},
}


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("path", MATRIX)
def test_matrix(edge: Edge, tokens: dict[str, str], caller: str, path: str):
    assert edge.get(path, tokens[caller]).status_code == MATRIX[path].get(caller, 403)


@pytest.mark.parametrize("path", [*MATRIX, "/", "/health/ready", "/v1/unknown"])
def test_nothing_is_served_without_a_token(edge: Edge, path: str):
    response = edge.get(path)
    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {"title": "Request refused", "status": 401}


@pytest.mark.parametrize(
    "path", ["/", "/health/ready", "/metrics", "/v1/unknown", "/v1/customers/1/", "//v1/customers/1"]
)
def test_unknown_routes_are_refused_with_a_valid_token(edge: Edge, tokens: dict[str, str], path: str):
    # The full address keeps httpx from reading `//v1` as a host name.
    assert edge.get(edge.url + path, tokens["customer-1"]).status_code == 403


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"])
def test_only_get_is_allowed(edge: Edge, tokens: dict[str, str], method: str):
    response = edge.http.request(method, "/v1/customers/1", headers={"authorization": f"Bearer {tokens['customer-1']}"})
    assert response.status_code in {403, 405}


def test_the_audit_log_names_the_person_in_the_token(edge: Edge, tokens: dict[str, str]):
    edge.get("/v1/customers/2", tokens["customer-1"])
    events = edge.get("/v1/audit/events?limit=100", tokens["auditor"]).json()["items"]
    refused = [event for event in events if event["resource"] == "customer:2" and not event["allowed"]]
    assert {event["role"] for event in refused} <= {"customer", "support"}
    assert all(len(event["subject"]) == 36 for event in refused)
