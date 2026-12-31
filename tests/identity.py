"""Creates demo users in the local Keycloak and signs them in. Never use this against a shared server.

Run it to get a token by hand: `uv run python identity.py customer 12347`.
"""

import argparse
import secrets
from pathlib import Path

import httpx

REALM = "rag"


class LocalIdentity:
    def __init__(self, url: str, admin_password: str):
        self.url = url
        self.http = httpx.Client(base_url=url, timeout=20)
        token = self._password_grant("master", "admin-cli", "admin", admin_password)["access_token"]
        self.http.headers["authorization"] = f"Bearer {token}"
        self.passwords: dict[str, str] = {}

    def _password_grant(self, realm: str, client: str, username: str, password: str) -> dict:
        form = {"grant_type": "password", "client_id": client, "username": username, "password": password}
        response = httpx.post(
            f"{self.url}/realms/{realm}/protocol/openid-connect/token", data=form | {"scope": "openid"}, timeout=20
        )
        assert response.status_code == 200, response.text
        return response.json()

    def _find(self, kind: str, **query: str) -> dict | None:
        return next(iter(self.http.get(f"/admin/realms/{REALM}/{kind}", params=query).raise_for_status().json()), None)

    def add_client(self, name: str, *, audience: bool = True, lifespan: int = 300) -> None:
        """Adds a client that accepts passwords. The real one only allows sign-in through the browser."""
        if self._find("clients", clientId=name):
            return
        app = self._find("clients", clientId="rag-app")
        mappers = [m for m in app["protocolMappers"] if audience or m["name"] != "audience"]
        for mapper in mappers:
            mapper.pop("id")
        client = {
            "clientId": name, "publicClient": True, "standardFlowEnabled": False, "directAccessGrantsEnabled": True,
            "fullScopeAllowed": False, "attributes": {"access.token.lifespan": str(lifespan)},
            "protocolMappers": mappers,
        }  # fmt: skip
        self.http.post(f"/admin/realms/{REALM}/clients", json=client).raise_for_status()

    def add_user(self, username: str, role: str | None = None, customer_id: int | None = None) -> str:
        """Creates the user, or gives an existing one a new password. Returns the token's subject."""
        attributes = {"app_role": [role] if role else [], "customer_id": [str(customer_id)] if customer_id else []}
        user = {
            "username": username, "enabled": True, "email": f"{username}@example.com", "emailVerified": True,
            "firstName": "Demo", "lastName": "User", "attributes": attributes,
        }  # fmt: skip
        if found := self._find("users", username=username, exact="true"):
            subject = found["id"]
            self.http.put(f"/admin/realms/{REALM}/users/{subject}", json=user).raise_for_status()
        else:
            created = self.http.post(f"/admin/realms/{REALM}/users", json=user).raise_for_status()
            subject = created.headers["location"].rsplit("/", 1)[1]
        password = self.passwords[username] = secrets.token_urlsafe(18)
        self.http.put(
            f"/admin/realms/{REALM}/users/{subject}/reset-password",
            json={"type": "password", "value": password, "temporary": False},
        ).raise_for_status()
        return subject

    def tokens(self, username: str, client: str = "demo") -> dict:
        return self._password_grant(REALM, client, username, self.passwords[username])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Print a token for a demo user of the local environment.")
    parser.add_argument("role", choices=["customer", "support", "analyst", "kb_editor", "auditor", "admin"])
    parser.add_argument("customer_id", type=int, nargs="?", help="needed when the role is customer")
    parser.add_argument("--url", default="http://localhost:8180")
    options = parser.parse_args()
    if options.role == "customer" and not options.customer_id:
        parser.error("a customer needs a customer_id")
    password_file = Path(__file__).parents[1] / ".local" / "credentials" / "keycloak_admin_password"
    local = LocalIdentity(options.url, password_file.read_text().strip())
    local.add_client("demo")
    name = f"demo-{options.role}" + (f"-{options.customer_id}" if options.customer_id else "")
    local.add_user(name, options.role, options.customer_id)
    print(local.tokens(name)["access_token"])
