import uuid
from collections.abc import Iterator

import pytest
from database import Database, load_seed, running_database


@pytest.fixture(scope="session")
def database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Database]:
    with running_database(f"db-test-{uuid.uuid4().hex[:8]}", tmp_path_factory.mktemp("secrets")) as started:
        load_seed(started)
        yield started
