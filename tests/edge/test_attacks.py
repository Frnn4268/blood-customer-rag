"""Attacks on the token, the headers and the path. Each one must fail at the gateway."""

import base64
import json
import socket
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from conftest import Edge
from containers import eventually
from identity import LocalIdentity


def encode(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


def decode(part: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def test_the_token_is_valid_before_it_is_altered(edge: Edge, tokens: dict[str, str]):
    """Without this, the tests below could pass for the wrong reason."""
    assert edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 200


def test_altered_or_unsigned_tokens_are_refused(edge: Edge, tokens: dict[str, str]):
    header, payload, signature = tokens["customer-1"].split(".")
    claims = decode(payload) | {"customer_id": "2"}
    unsigned = encode({"alg": "none", "typ": "JWT"})
    forged = {
        "changed claim": f"{header}.{encode(claims)}.{signature}",
        "no signature": f"{header}.{payload}.",
        "alg none": f"{unsigned}.{encode(claims)}.",
        "alg none, old signature": f"{unsigned}.{payload}.{signature}",
        "symmetric key": f"{encode(decode(header) | {'alg': 'HS256'})}.{payload}.{signature}",
        "unknown key": f"{encode(decode(header) | {'kid': 'other'})}.{payload}.{signature}",
        "not a token": "abc",
    }
    assert {name: edge.get("/v1/customers/2", token).status_code for name, token in forged.items()} == dict.fromkeys(
        forged, 401
    )


@pytest.mark.usefixtures("tokens")
def test_other_tokens_from_the_same_server_are_refused(edge: Edge, identity: LocalIdentity):
    issued = identity.tokens("customer-1")
    identity.add_client("other-app", audience=False)
    other = identity.tokens("customer-1", "other-app")["access_token"]
    admin = identity.http.headers["authorization"].removeprefix("Bearer ")
    for token in (issued["id_token"], issued["refresh_token"], other, admin):
        assert edge.get("/v1/customers/1", token).status_code in {401, 403}


@pytest.mark.usefixtures("tokens")
def test_expired_tokens_are_refused(edge: Edge, identity: LocalIdentity):
    identity.add_client("short", lifespan=1)
    token = identity.tokens("customer-1", "short")["access_token"]
    assert edge.get("/v1/customers/1", token).status_code == 200
    eventually(lambda: edge.get("/v1/customers/1", token).status_code == 401, seconds=15)


def test_a_token_in_the_url_is_ignored(edge: Edge, tokens: dict[str, str]):
    assert edge.get(f"/v1/customers/1?access_token={tokens['customer-1']}").status_code == 401


@pytest.mark.parametrize(
    "forged",
    [
        [("x-auth-customer-id", "2")],
        [("X-Auth-Customer-Id", "2"), ("X-AUTH-ROLE", "customer")],
        [("x-auth-role", "auditor"), ("x-auth-subject", "x")],
        [("x-auth-customer-id", "1"), ("x-auth-customer-id", "2")],
    ],
)
def test_identity_headers_from_the_client_are_ignored(edge: Edge, tokens: dict[str, str], forged: list):
    assert edge.get("/v1/customers/1", tokens["customer-1"], forged).json()["id"] == 1
    assert edge.get("/v1/customers/2", tokens["customer-1"], forged).status_code == 404
    assert edge.get("/v1/audit/events", tokens["customer-1"], forged).status_code == 403
    assert edge.get("/v1/customers/1", headers=forged).status_code == 401


def test_a_missing_claim_cannot_be_filled_in_by_the_client(edge: Edge, tokens: dict[str, str]):
    """Envoy writes no header for a missing claim, so a copy from the client must not take its place."""
    forged = [("x-auth-customer-id", "1"), ("x-auth-role", "customer")]
    assert edge.get("/v1/customers/1", tokens["customer-without-id"], forged).status_code == 403
    assert edge.get("/v1/customers/1", tokens["no-role"], forged).status_code == 403
    # Support may use this route, and must not become customer 2 on the way.
    assert edge.get("/v1/customers/2", tokens["support"], [("x-auth-customer-id", "2")]).status_code == 404


def test_forged_identity_never_reaches_the_api(edge: Edge, tokens: dict[str, str]):
    """The API answers 401 to a malformed customer id, so 200 proves that the gateway removed it."""
    forged = [("x-auth-customer-id", "not-a-number")]
    assert edge.get("/v1/customers/1", tokens["support"], forged).status_code == 200


def test_headers_that_only_look_like_identity_are_refused(edge: Edge, tokens: dict[str, str]):
    assert edge.get("/v1/customers/1", tokens["customer-1"], [("x_auth_role", "auditor")]).status_code == 400


@pytest.mark.parametrize(
    "path",
    ["/v1/customers/1/../../audit/events", "/v1/customers/%2e%2e/audit/events", "/v1/customers/1%2f..%2f2",
     "/v1/customers/1%5c..%5c2", "/health/live/../../v1/audit/events", "/health/live/", "/health/live;/v1/audit/events",
     "/v1/audit/events?x=/health/live", "/v1/audit/events#/health/live"],
)  # fmt: skip
def test_path_tricks_do_not_change_the_permission(edge: Edge, tokens: dict[str, str], path: str):
    """Sent as raw bytes, because HTTP libraries tidy up the path first."""
    trust = ssl.create_default_context(cafile=str(edge.credentials / "gateway.crt"))
    trust.minimum_version = ssl.TLSVersion.TLSv1_2
    port = httpx.URL(edge.url).port
    for token, refused in (("", {400, 401, 404}), (tokens["customer-1"], {307, 400, 403, 404})):
        bearer = f"authorization: Bearer {token}\r\n" if token else ""
        with (
            socket.create_connection(("localhost", port), 10) as raw,
            trust.wrap_socket(raw, server_hostname="localhost") as connection,
        ):
            connection.sendall(f"GET {path} HTTP/1.1\r\nhost: localhost\r\n{bearer}connection: close\r\n\r\n".encode())
            status = int(connection.recv(4096).split(b" ")[1])
        assert status in refused, (path, bool(token), status)


@pytest.mark.usefixtures("tokens")
def test_users_cannot_change_their_own_role_or_customer(identity: LocalIdentity):
    """Keycloak lets people edit their profile, and these two attributes decide what they can see."""
    admin = identity.http
    account = next(c for c in admin.get("/admin/realms/rag/clients?clientId=account").json())
    roles = [
        r for r in admin.get(f"/admin/realms/rag/clients/{account['id']}/roles").json() if r["name"] == "manage-account"
    ]
    client = next(c for c in admin.get("/admin/realms/rag/clients?clientId=demo").json())
    scope = f"/admin/realms/rag/clients/{client['id']}/scope-mappings/clients/{account['id']}"
    admin.post(scope, json=roles).raise_for_status()
    admin.put(f"/admin/realms/rag/clients/{client['id']}", json=client | {
        "protocolMappers": client["protocolMappers"] + [{
            "name": "account", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
            "config": {"included.client.audience": "account", "access.token.claim": "true"},
        }],
    }).raise_for_status()  # fmt: skip
    token = identity.tokens("customer-1")["access_token"]
    me = {"authorization": f"Bearer {token}", "accept": "application/json"}
    profile = httpx.get(f"{identity.url}/realms/rag/account/", headers=me)
    assert profile.status_code == 200, profile.text
    body = profile.json()
    body["firstName"] = "Changed"
    httpx.post(f"{identity.url}/realms/rag/account/", headers=me, json=body).raise_for_status()
    body["attributes"] = {"app_role": ["auditor"], "customer_id": ["2"]}
    httpx.post(f"{identity.url}/realms/rag/account/", headers=me, json=body)
    claims = decode(identity.tokens("customer-1")["access_token"].split(".")[1])
    assert claims["given_name"] == "Changed", "the profile must be editable, or this test proves nothing"
    assert (claims["app_role"], claims["customer_id"]) == ("customer", "1")


@pytest.mark.usefixtures("tokens")
def test_the_browser_client_does_not_accept_passwords(identity: LocalIdentity):
    with pytest.raises(AssertionError, match="unauthorized_client"):
        identity.tokens("customer-1", "rag-app")


def test_old_tls_versions_are_refused(edge: Edge):
    def handshake(version: str) -> str:
        result = subprocess.run(
            ["openssl", "s_client", "-connect", f"localhost:{httpx.URL(edge.url).port}", version,
             "-cipher", "ALL:@SECLEVEL=0"],
            input="", capture_output=True, text=True, timeout=15,
        )  # fmt: skip
        return result.stdout + result.stderr

    # The alert comes from the gateway, so this cannot pass because the client gave up.
    assert "alert protocol version" in handshake("-tls1_1")
    assert "alert" not in handshake("-tls1_2")


def test_security_headers_are_on_every_answer(edge: Edge, tokens: dict[str, str]):
    for response in (edge.get("/health/live"), edge.get("/"), edge.get("/v1/customers/1", tokens["customer-1"])):
        assert response.headers["strict-transport-security"] == "max-age=31536000"
        assert response.headers.get_list("x-content-type-options") == ["nosniff"]
        assert response.headers.get_list("cross-origin-resource-policy") == ["same-origin"]
        assert response.headers.get_list("cache-control") == ["no-store"]
        assert response.headers["server"] == "gateway"


def test_internal_services_are_not_published(edge: Edge):
    published = json.loads("[" + ",".join(edge.compose("ps", "--format", "json").splitlines()) + "]")
    ports = {s["Service"]: [p for p in s["Publishers"] or [] if p["PublishedPort"]] for s in published}
    assert {name for name, found in ports.items() if found} == {"gateway", "identity"}
    assert all(p["URL"] == "127.0.0.1" for found in ports.values() for p in found)


def test_one_user_cannot_use_up_the_limit_of_another(edge: Edge, tokens: dict[str, str]):
    with ThreadPoolExecutor(20) as pool:
        busy = list(
            pool.map(lambda _: edge.get("/v1/reports/sales-by-country", tokens["analyst"]).status_code, range(120))
        )
    assert set(busy) == {200, 429}
    assert edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 200


def test_unverified_requests_are_limited_too(edge: Edge):
    with ThreadPoolExecutor(20) as pool:
        busy = list(pool.map(lambda _: edge.get("/v1/customers/1", "abc").status_code, range(600)))
    assert set(busy) == {401, 429}
    time.sleep(5)  # The limit is per address, so the other tests need it back.


def test_logs_hold_who_and_what_but_no_token(edge: Edge, tokens: dict[str, str]):
    edge.get("/v1/audit/events?secret=in-query", tokens["customer-1"])
    logs = edge.compose("logs", "--no-log-prefix", "gateway")
    assert tokens["customer-1"].split(".")[2] not in logs
    assert "in-query" not in logs
    lines = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
    assert any(
        line["status"] == 403 and line["role"] == "customer" and line["path"] == "/v1/audit/events" for line in lines
    )


def test_everything_is_refused_while_the_policy_is_down(edge: Edge, tokens: dict[str, str]):
    edge.compose("stop", "--timeout", "2", "policy")
    try:
        assert edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 503
    finally:
        edge.compose("start", "policy")
    eventually(lambda: edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 200)
