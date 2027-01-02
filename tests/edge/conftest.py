"""The Compose environment, shared by every test in this folder."""

from collections.abc import Iterator

import pytest
from database import SEED
from environment import Edge, running, signed_in
from identity import LocalIdentity


@pytest.fixture(scope="session")
def edge() -> Iterator[Edge]:
    with running() as started:
        yield started


@pytest.fixture(scope="session")
def identity(edge: Edge) -> LocalIdentity:
    return signed_in(edge)


@pytest.fixture(scope="session")
def tokens(edge: Edge, identity: LocalIdentity) -> dict[str, str]:
    """One access token per kind of caller, with the sample data loaded."""
    subjects = {
        "customer-1": identity.add_user("customer-1", "customer", 1),
        "customer-2": identity.add_user("customer-2", "customer", 2),
        "support": identity.add_user("support", "support"),
        "analyst": identity.add_user("analyst", "analyst"),
        "kb_editor": identity.add_user("kb_editor", "kb_editor"),
        "second-editor": identity.add_user("second-editor", "kb_editor"),
        "auditor": identity.add_user("auditor", "auditor"),
        "admin": identity.add_user("admin", "admin"),
        "no-role": identity.add_user("no-role"),
        "customer-without-id": identity.add_user("customer-without-id", "customer"),
    }
    edge.sql(SEED + f"INSERT INTO app.support_assignments VALUES ('{subjects['support']}', 1);")
    return {name: identity.tokens(name)["access_token"] for name in subjects}
