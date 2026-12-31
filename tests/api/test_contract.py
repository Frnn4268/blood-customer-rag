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
    "auditor": {"x-auth-role": "auditor", "x-auth-subject": "x1"},
    "anonymous": {},
}


@pytest.fixture(autouse=True)
def agents_are_working(service: Stack) -> None:
    """Without this, every question gets 503 and the other answers are never checked."""
    service.database.admin(
        "TRUNCATE chat.requests, chat.questions, chat.model_calls, chat.workers;"
        " INSERT INTO chat.workers VALUES ('agents', now() + '1 hour')"
    )


CHECKS = [not_a_server_error, status_code_conformance, content_type_conformance, response_schema_conformance]


@pytest.mark.parametrize("caller", CALLERS)
@schema.parametrize()
@settings(max_examples=25, derandomize=True, deadline=None, suppress_health_check=list(HealthCheck))
def test_answers_match_the_contract(service: Stack, case: schemathesis.Case, caller: str):
    response = case.call(base_url=service.url, headers=CALLERS[caller])
    case.validate_response(response, checks=CHECKS)


@pytest.mark.parametrize(
    ("path", "record"), [("/v1/customers/{id}", 1), ("/v1/customers/{id}/orders", 1), ("/v1/orders/{id}", "O1")]
)
def test_existing_records_match_the_contract(service: Stack, path: str, record: object):
    """Generated ids rarely exist, so the successful answers are checked on known records."""
    case = schema[path]["GET"].Case(path_parameters={"id": record})
    response = case.call(base_url=service.url, headers=CALLERS["customer"])
    assert response.status_code == 200
    case.validate_response(response, checks=CHECKS)
