"""What a caller sees while one part is broken or frozen, and whether the service comes back by itself."""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from containers import eventually
from environment import Edge


@contextmanager
def broken(edge: Edge, action: str, undo: str, service: str) -> Iterator[None]:
    edge.compose(action, service)
    try:
        yield
    finally:
        edge.compose(undo, service)


def works(edge: Edge, tokens: dict[str, str]) -> bool:
    return edge.get("/v1/customers/1", tokens["customer-1"]).status_code == 200


@pytest.mark.parametrize(
    ("service", "action", "undo"),
    [("db", "pause", "unpause"), ("pgbouncer", "stop", "start"), ("api", "pause", "unpause"),
     ("api", "stop", "start")],
)  # fmt: skip
def test_a_broken_part_gives_a_clean_error_and_recovers(
    edge: Edge, tokens: dict[str, str], service: str, action: str, undo: str
):
    assert eventually(lambda: works(edge, tokens))
    with broken(edge, action, undo, service):
        response = edge.get("/v1/customers/1", tokens["customer-1"])
        assert response.status_code in {503, 504}
        assert response.elapsed.total_seconds() < 11
        assert response.headers["content-type"] == "application/problem+json"
        for private in ("Ana", "postgres", "sql", "upstream", "envoy"):
            assert private not in response.text
    assert eventually(lambda: works(edge, tokens), 60)


@pytest.mark.parametrize("service", ["identity", "graph", "docs", "agents"])
def test_the_rest_works_without_a_part_it_does_not_need(edge: Edge, tokens: dict[str, str], service: str):
    assert eventually(lambda: works(edge, tokens))
    with broken(edge, "pause", "unpause", service):
        assert works(edge, tokens)
