import uuid
from collections.abc import Iterator

import pytest
from database import Database, load_seed, running_database
from evaluate import ASSETS, ROOT
from rag import knowledge
from rag.ingest import store_bundled
from rag.models import Embedder
from rag.search import Search


@pytest.fixture(scope="session")
def embedder() -> Embedder:
    assert ASSETS.exists(), "run `make assets` first"
    return Embedder(ASSETS / "models" / "embedder")


@pytest.fixture(scope="session")
def search(embedder: Embedder) -> Search:
    return Search(embedder)


@pytest.fixture(scope="session")
def documents() -> list[knowledge.Document]:
    return [knowledge.parse(file.stem, file.read_bytes()) for file in sorted((ROOT / "data" / "policies").glob("*.md"))]


@pytest.fixture(scope="session")
def database(
    tmp_path_factory: pytest.TempPathFactory, embedder: Embedder, documents: list[knowledge.Document]
) -> Iterator[Database]:
    with running_database(f"kb-test-{uuid.uuid4().hex[:8]}", tmp_path_factory.mktemp("secrets")) as started:
        load_seed(started)
        with started.session("ingest") as connection:
            store_bundled(connection, embedder, documents)
            connection.commit()
        yield started
