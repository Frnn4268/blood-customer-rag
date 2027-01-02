"""Generates requests from the OpenAPI contract and checks that every answer matches it."""

from pathlib import Path

import pytest
import schemathesis
from conftest import Stack
from hypothesis import HealthCheck, settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)

schema = schemathesis.openapi.from_path(Path(__file__).parents[2] / "api" / "openapi.yaml")

CALLERS = {
    "customer": {"x-auth-role": "customer", "x-auth-subject": "u1", "x-auth-customer-id": "1"},
    "support": {"x-auth-role": "support", "x-auth-subject": "agent-1"},
    "analyst": {"x-auth-role": "analyst", "x-auth-subject": "a1"},
    "kb_editor": {"x-auth-role": "kb_editor", "x-auth-subject": "e1"},
    "auditor": {"x-auth-role": "auditor", "x-auth-subject": "x1"},
    "anonymous": {},
}


@pytest.fixture(autouse=True)
def agents_are_working(service: Stack) -> None:
    """Without this, every question gets 503 and the other answers are never checked."""
    service.database.admin(
        "TRUNCATE chat.requests, chat.questions, chat.model_calls, chat.workers; DELETE FROM kb.uploads;"
        " INSERT INTO chat.workers VALUES ('agents', now() + '1 hour')"
    )


# The last one is too old for the report.
CALLS = """
INSERT INTO chat.model_calls (occurred_at, agent, model, input_tokens, output_tokens, cache_read_tokens,
                              cache_write_tokens, cost_usd, milliseconds, outcome)
VALUES (now(), 'writer', 'opus', 10, 1, 0, 0, 0.1, 5, 'end_turn'),
       (now(), 'writer', 'opus', 20, 2, 0, 0, 0.2, 5, 'refusal'),
       (now() - interval '31 days', 'writer', 'opus', 20, 2, 0, 0, 0.2, 5, 'end_turn')
"""

CHECKS = [not_a_server_error, status_code_conformance, content_type_conformance, response_schema_conformance]


@pytest.mark.parametrize("caller", CALLERS)
@schema.parametrize()
@settings(max_examples=25, derandomize=True, deadline=None, suppress_health_check=list(HealthCheck))
def test_answers_match_the_contract(service: Stack, case: schemathesis.Case, caller: str):
    response = case.call(base_url=service.url, headers=CALLERS[caller])
    case.validate_response(response, checks=CHECKS)


@pytest.mark.parametrize("caller", ["analyst", "auditor", "admin"])
def test_usage_matches_the_contract(service: Stack, caller: str):
    service.database.admin(CALLS)
    case = schema["/v1/reports/usage"]["GET"].Case()
    response = case.call(base_url=service.url, headers={"x-auth-role": caller, "x-auth-subject": "r1"})
    case.validate_response(response, checks=CHECKS)
    writer = {"agent": "writer", "model": "opus", "cache_read_tokens": 0, "cache_write_tokens": 0}
    assert [{key: value for key, value in item.items() if key != "day"} for item in response.json()["items"]] == [
        writer | {"calls": 2, "failed_calls": 1, "input_tokens": 30, "output_tokens": 3, "cost_usd": "0.300000"}
    ]


@pytest.mark.parametrize("role", ["customer", "support", "kb_editor"])
def test_other_roles_see_no_usage(service: Stack, role: str):
    service.database.admin(CALLS)
    assert service.get("/v1/reports/usage", role=role, subject="u1", customer_id=1).json() == {"items": []}


@pytest.mark.parametrize(
    ("path", "record"), [("/v1/customers/{id}", 1), ("/v1/customers/{id}/orders", 1), ("/v1/orders/{id}", "O1")]
)
def test_existing_records_match_the_contract(service: Stack, path: str, record: object):
    """Generated ids rarely exist, so the successful answers are checked on known records."""
    case = schema[path]["GET"].Case(path_parameters={"id": record})
    response = case.call(base_url=service.url, headers=CALLERS["customer"])
    assert response.status_code == 200
    case.validate_response(response, checks=CHECKS)
