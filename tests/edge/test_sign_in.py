"""The sign-in a person uses in the browser: authorization code with PKCE."""

import base64
import hashlib
import html
import re
import secrets

import httpx
import pytest
from conftest import Edge
from environment import signed_in
from identity import LocalIdentity

REDIRECT = "https://localhost:8443/docs/oauth2-redirect.html"


def start(identity: LocalIdentity, browser: httpx.Client, **changes: str | None) -> httpx.Response:
    query = {
        "client_id": "rag-app", "response_type": "code", "scope": "openid", "redirect_uri": REDIRECT, "state": "s",
    } | changes  # fmt: skip
    url = f"{identity.url}/realms/rag/protocol/openid-connect/auth"
    return browser.get(url, params={key: value for key, value in query.items() if value is not None})


def sign_in(identity: LocalIdentity, challenge: str) -> str:
    """Fills in the login form and returns the one-time code."""
    with httpx.Client(timeout=20) as browser:
        page = start(identity, browser, code_challenge=challenge, code_challenge_method="S256")
        assert page.status_code == 200, page.text
        # The form names the public address, and the test environment uses another port.
        action = html.unescape(re.search(r'action="([^"]+)"', page.text)[1])
        # httpx keeps Secure cookies away from plain HTTP. Browsers make an exception for localhost.
        cookies = "; ".join(f"{cookie.name}={cookie.value}" for cookie in browser.cookies.jar)
        signed_in = browser.post(
            action.replace("http://localhost:8180", identity.url),
            data={"username": "customer-1", "password": identity.passwords["customer-1"]},
            headers={"cookie": cookies},
        )
    assert signed_in.status_code == 302, signed_in.text
    assert signed_in.headers["location"].startswith(REDIRECT)
    return httpx.URL(signed_in.headers["location"]).params["code"]


@pytest.mark.usefixtures("tokens")
def test_a_person_can_sign_in_and_use_the_api(edge: Edge, identity: LocalIdentity):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

    def exchange(code: str, verifier: str) -> httpx.Response:
        form = {
            "grant_type": "authorization_code", "client_id": "rag-app", "redirect_uri": REDIRECT,
            "code": code, "code_verifier": verifier,
        }  # fmt: skip
        return httpx.post(f"{identity.url}/realms/rag/protocol/openid-connect/token", data=form, timeout=20)

    stolen = sign_in(identity, challenge)
    assert exchange(stolen, "x" * 64).status_code == 400, "a code must be useless without its verifier"
    assert exchange(stolen, verifier).status_code == 400, "a code must work only once"

    issued = exchange(sign_in(identity, challenge), verifier)
    assert issued.status_code == 200, issued.text
    token = issued.json()["access_token"]
    assert edge.get("/v1/customers/1", token).json()["id"] == 1
    assert edge.get("/v1/customers/2", token).status_code == 404


@pytest.mark.parametrize(
    "address",
    ["https://evil.example/", f"{REDIRECT}.evil.example", "https://localhost:8443/", "http://localhost:8443/docs/"],
)
def test_sign_in_never_redirects_to_another_address(identity: LocalIdentity, address: str):
    with httpx.Client(timeout=20) as browser:
        response = start(identity, browser, redirect_uri=address, code_challenge="x" * 43, code_challenge_method="S256")
    assert response.status_code == 400
    assert "location" not in response.headers


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({}, "invalid_request"),
        ({"code_challenge": "x" * 43, "code_challenge_method": "plain"}, "invalid_request"),
        ({"response_type": "token"}, "unauthorized_client"),
    ],
    ids=["no PKCE", "weak PKCE", "implicit flow"],
)
def test_unsafe_ways_to_sign_in_are_refused(identity: LocalIdentity, changes: dict, error: str):
    with httpx.Client(timeout=20) as browser:
        response = start(identity, browser, **changes)
    assert response.status_code == 302
    assert f"error={error}" in response.headers["location"]


def test_the_documentation_is_served_safely(edge: Edge):
    page = edge.get("/docs/")
    assert page.status_code == 200
    assert "swagger-ui" in page.text
    assert "script-src 'self';" in page.headers["content-security-policy"]
    assert "<script>" not in page.text, "the content security policy would block it"
    settings = edge.get("/docs/swagger-initializer.js").text
    contract = re.search(r'url: "([^"]+)"', settings)[1]
    assert "openIdConnect" in edge.http.get(httpx.URL(edge.url + "/docs/").join(contract)).text


@pytest.mark.parametrize("path", ["/docsx", "/docs/../v1/audit/events", "/docs/%2e%2e/v1/audit/events"])
def test_the_public_documentation_opens_nothing_else(edge: Edge, path: str):
    # `Request` with a raw path, because httpx would resolve the dots.
    request = edge.http.build_request("GET", "/")
    request.url = request.url.copy_with(raw_path=path.encode())
    assert edge.http.send(request).status_code == 401


def test_accounts_survive_a_new_sign_in_server(edge: Edge):
    """The last test that signs in, because the new server gets another port."""
    signed_in(edge).add_user("lasting", "customer", 1)
    edge.compose("up", "-d", "--wait", "--force-recreate", "--no-deps", "identity")
    keycloak = signed_in(edge)
    found = keycloak.http.get("/admin/realms/rag/users", params={"username": "lasting", "exact": "true"}).json()
    assert [user["attributes"]["customer_id"] for user in found] == [["1"]]
