"""Checks permissions through the running API, as a second look at what PostgreSQL enforces."""

import secrets

import httpx
import pytest
from conftest import Stack
from database import load_seed

CUSTOMER_1 = {"role": "customer", "subject": "u1", "customer_id": 1}
SUPPORT_1 = {"role": "support", "subject": "agent-1"}  # Assigned to customers 1 and 3.
AUDITOR = {"role": "auditor", "subject": "x1"}

ALLOWED = [(CUSTOMER_1, 1), (SUPPORT_1, 1), (SUPPORT_1, 3)]
REFUSED = [
    (CUSTOMER_1, 2),
    (SUPPORT_1, 2),
    ({"role": "customer", "subject": "u1"}, 1),
    ({"role": "analyst", "subject": "a1", "customer_id": 1}, 1),
    ({"role": "kb_editor", "subject": "k1", "customer_id": 1}, 1),
    ({"role": "auditor", "subject": "x1", "customer_id": 1}, 1),
    ({"role": "admin", "subject": "r1", "customer_id": 1}, 1),
    ({"role": "customer' OR '1'='1", "subject": "u1", "customer_id": 1}, 1),
]


def paths(customer: int) -> list[str]:
    return [f"/v1/customers/{customer}", f"/v1/customers/{customer}/orders", f"/v1/orders/O{customer}"]


@pytest.mark.parametrize(("caller", "customer"), ALLOWED)
def test_permitted_callers_read_the_customer_and_their_orders(service: Stack, caller: dict, customer: int):
    assert [service.get(path, **caller).status_code for path in paths(customer)] == [200, 200, 200]


@pytest.mark.parametrize(("caller", "customer"), REFUSED)
def test_other_callers_get_the_same_answer_as_for_a_missing_record(service: Stack, caller: dict, customer: int):
    for path, missing in zip(paths(customer), paths(999), strict=True):
        refused, absent = service.get(path, **caller), service.get(missing, **caller)
        assert (refused.status_code, refused.json()) == (404, absent.json())


def test_responses_hold_exactly_the_documented_data(service: Stack):
    assert service.get("/v1/customers/1", **CUSTOMER_1).json() == {
        "id": 1, "full_name": "Ana Uno", "email": "ana@example.com", "country": "Guatemala",
    }  # fmt: skip
    order = service.get("/v1/orders/O1", **CUSTOMER_1).json()
    assert order.pop("placed_at").endswith("+00:00")
    assert order == {
        "id": "O1", "cancelled": False, "total": "20.00",
        "items": [{"line": 1, "product_code": "P1", "description": "Lamp", "quantity": 2, "unit_price": "10.0000"}],
    }  # fmt: skip


@pytest.mark.parametrize(
    "path", ["/v1/customers/1", "/v1/orders/O1", "/v1/reports/sales-by-country", "/v1/audit/events"]
)
@pytest.mark.parametrize(
    "caller",
    [{}, {"role": "customer"}, {"subject": "u1"}, {"role": "customer", "subject": "u1", "customer_id": "1 OR 1=1"},
     {"role": "customer", "subject": "u1", "customer_id": "-1"}],
)  # fmt: skip
def test_incomplete_or_malformed_identity_is_refused(service: Stack, path: str, caller: dict):
    assert service.get(path, **caller).status_code == 401


@pytest.mark.parametrize(
    "path",
    ["/v1/customers/abc", "/v1/customers/0", "/v1/customers/-1", "/v1/customers/99999999999999999999",
     "/v1/customers/1/orders?limit=0", "/v1/customers/1/orders?limit=101", "/v1/customers/1/orders?limit=x",
     "/v1/customers/1/orders?limit=1&limit=2", "/v1/customers/1/orders?after=%ff",
     "/v1/orders/" + "0" * 41, "/v1/customers/1/orders?after=" + "0" * 41, "/v1/orders/O%201", "/v1/orders/%C3%B1"],
)  # fmt: skip
def test_invalid_input_is_a_client_error(service: Stack, path: str):
    assert service.get(path, **CUSTOMER_1).status_code == 400


@pytest.mark.parametrize("attack", ["O1' OR '1'='1", "O1; DROP TABLE app.orders", "O1'--", "%00", "O2", "$1", "\\"])
def test_order_id_is_never_run_as_sql(service: Stack, attack: str):
    response = service.get(f"/v1/orders/{httpx.QueryParams({'x': attack})['x']}", **CUSTOMER_1)
    assert response.status_code in {400, 404}
    assert service.get("/v1/orders/O1", **CUSTOMER_1).status_code == 200


def test_orders_are_paged_without_gaps_or_repeats(service: Stack):
    with service.database.session("ingest") as connection:
        connection.execute("INSERT INTO app.customers VALUES (50, 'Pager', 'pager@example.com', 'Peru')")
        # Equal timestamps, because the id has to break ties.
        connection.execute(
            "INSERT INTO app.orders SELECT 'P' || n, 50, '2026-01-01Z', false FROM generate_series(1, 7) n"
        )
        connection.commit()
    caller, seen, after = {"role": "customer", "subject": "p", "customer_id": 50}, [], ""
    while page := service.get(f"/v1/customers/50/orders?limit=3{after}", **caller).json()["items"]:
        seen += [order["id"] for order in page]
        after = f"&after={page[-1]['id']}"
    assert seen == [f"P{n}" for n in range(7, 0, -1)]


def test_a_foreign_cursor_reveals_nothing(service: Stack):
    assert service.get("/v1/customers/1/orders?after=O2", **CUSTOMER_1).json() == {"items": []}


def test_only_analysts_get_sales_totals(service: Stack):
    report = "/v1/reports/sales-by-country"
    items = service.get(report, role="analyst", subject="a1").json()["items"]
    assert items == [{"country": "Guatemala", "customers": 5, "orders": 5, "revenue": "100.00"}]
    for caller in (CUSTOMER_1, SUPPORT_1, AUDITOR, {"role": "admin", "subject": "r1"}):
        assert service.get(report, **caller).json() == {"items": []}


@pytest.mark.parametrize(
    ("path", "action", "resource"),
    [
        ("/v1/customers/2", "customer.read", "customer:2"),
        ("/v1/customers/2/orders", "order.list", "customer:2"),
        ("/v1/orders/O2", "order.read", "order:O2"),
    ],
)
def test_refused_reads_are_audited_with_the_trace(service: Stack, path: str, action: str, resource: str):
    trace = secrets.token_hex(16)
    assert service.get(path, **CUSTOMER_1, traceparent=f"00-{trace}-00f067aa0ba902b7-01").status_code == 404
    events = service.get("/v1/audit/events?limit=100", **AUDITOR).json()["items"]
    event = next(event for event in events if event["trace_id"] == trace)
    assert {key: event[key] for key in ("db_user", "subject", "role", "action", "resource", "allowed")} == {
        "db_user": "api", "subject": "u1", "role": "customer",
        "action": action, "resource": resource, "allowed": False,
    }  # fmt: skip


@pytest.mark.parametrize("role", ["customer", "support", "analyst", "kb_editor", "admin"])
def test_only_auditors_read_the_audit_log(service: Stack, role: str):
    assert service.get("/v1/audit/events", role=role, subject="u1", customer_id=1).json() == {"items": []}


def test_nothing_is_returned_when_it_cannot_be_audited(stack: Stack):
    load_seed(stack.database)
    assert stack.get("/v1/customers/1", **CUSTOMER_1).status_code == 200
    with stack.database.session("migrator") as connection:
        connection.execute("REVOKE INSERT (action, resource, allowed, trace_id) ON audit.events FROM api_access")
        connection.commit()
    response = stack.get("/v1/customers/1", **CUSTOMER_1)
    assert response.status_code == 500
    assert "Ana" not in response.text
    assert "audit" not in response.text
