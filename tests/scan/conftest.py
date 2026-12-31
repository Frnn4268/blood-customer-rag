"""The whole environment with higher limits, shared by the scanner and the load test."""

import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from database import SEED
from environment import ROOT, Edge, running, signed_in

# The scanner asks for the examples of the contract, so they have to exist. The agents never start, so a question waits.
EXAMPLES = """
INSERT INTO app.customers VALUES (12347, 'Example', 'example@example.com', 'Guatemala');
INSERT INTO app.orders VALUES ('536365', 12347, now(), false);
INSERT INTO app.order_items VALUES ('536365', 1, 'P1', 1, 10);
INSERT INTO chat.workers VALUES ('test', now() + '1 day');
"""


@pytest.fixture(scope="session")
def edge() -> Iterator[Edge]:
    real = (ROOT / "deploy" / "compose" / "envoy.yaml").read_text()
    higher = real
    for limit in ("max_tokens: 200, tokens_per_fill: 50,", "max_tokens: 50, tokens_per_fill: 10,"):
        assert higher.count(limit) == 1, "The limits of the gateway changed, so this test has to change too."
        higher = higher.replace(limit, "max_tokens: 2000, tokens_per_fill: 1000,")
    # Docker Desktop shares the temporary folder.
    with tempfile.TemporaryDirectory(prefix="scan-") as folder:
        config = Path(folder) / "envoy.yaml"
        config.write_text(higher)
        config.chmod(0o644)
        Path(folder).chmod(0o755)
        with running("tests/scan/limits.yaml", GATEWAY_CONFIG=str(config)) as started:
            started.sql(SEED + EXAMPLES)
            yield started


@pytest.fixture(scope="session")
def tokens(edge: Edge) -> dict[str, str]:
    """They last longer than usual, because a scan takes minutes."""
    identity = signed_in(edge)
    identity.add_client("scan", lifespan=3600)
    support = identity.add_user("support", "support")
    edge.sql(f"INSERT INTO app.support_assignments VALUES ('{support}', 1), ('{support}', 12347);")
    identity.add_user("customer", "customer", 1)
    for role in ("analyst", "auditor"):
        identity.add_user(role, role)
    return {
        name: identity.tokens(name, "scan")["access_token"] for name in ("support", "customer", "analyst", "auditor")
    }
