"""The product graph on a real FalkorDB, and the agent that uses it."""

from collections.abc import Callable, Iterator

import numpy as np
import pytest
from claude_double import FakeClaude, cited
from conftest import Queue, replies
from containers import docker
from graph import Graph, running_graph
from rag.graph import MIN_CUSTOMERS, GraphUnavailable, Products, load, pairs
from redis import Redis
from redis.exceptions import ConnectionError as Unreachable
from redis.exceptions import NoPermissionError, RedisError, ResponseError

ADVICE = {"topic": "products", "searches": [], "orders": [], "products": []}


@pytest.fixture(scope="module")
def graph(database) -> Iterator[Graph]:
    """30 customers bought a lamp and a candle, 25 a lamp and a rug, and one of them a very private item."""
    database.admin("""
        INSERT INTO app.customers SELECT n, 'C', n || '@example.com', 'Malta' FROM generate_series(101, 130) AS n;
        INSERT INTO app.products VALUES
            ('90001', 'RED LAMP'), ('90002', 'WAX CANDLE'), ('90003', 'BIG RUG'), ('90004', 'SECRET GIFT'),
            ('90005', 'CANCELLED CUP'),
            ('POST', 'POSTAGE');
        INSERT INTO app.orders SELECT 'G' || n, n, now(), false FROM generate_series(101, 130) AS n;
        INSERT INTO app.order_items SELECT 'G' || n, 1, '90001', 1, 1 FROM generate_series(101, 130) AS n;
        INSERT INTO app.order_items SELECT 'G' || n, 2, '90002', 1, 1 FROM generate_series(101, 130) AS n;
        INSERT INTO app.order_items SELECT 'G' || n, 3, '90003', 1, 1 FROM generate_series(101, 125) AS n;
        INSERT INTO app.order_items SELECT 'G' || n, 5, 'POST', 1, 1 FROM generate_series(101, 130) AS n;
        INSERT INTO app.order_items VALUES ('G101', 4, '90004', 1, 1);
        INSERT INTO app.orders VALUES ('G0', 1, now() + interval '1 day', false);
        INSERT INTO app.order_items VALUES ('G0', 1, '90001', 1, 1);
        INSERT INTO app.orders SELECT 'GC' || n, n, now(), true FROM generate_series(101, 130) AS n;
        INSERT INTO app.order_items SELECT 'GC' || n, 1, '90005', 1, 1 FROM generate_series(101, 130) AS n;
        INSERT INTO app.orders VALUES ('G3', 3, now() + interval '2 days', false);
        INSERT INTO app.order_items VALUES ('G3', 1, '90003', 1, 1);
    """)
    try:
        with running_graph() as started:
            with database.session("ingest") as connection:
                # Twice, because `make data` can run again.
                assert load(connection, started.connect("ingest")) == (3, 3)
                assert load(connection, started.connect("ingest")) == (3, 3)
            yield started
    finally:
        database.admin(
            "DELETE FROM app.order_items WHERE order_id LIKE 'G%'; DELETE FROM app.orders WHERE id LIKE 'G%'"
        )


@pytest.fixture
def advise(graph: Graph, queue: Queue) -> Callable[..., tuple[tuple, FakeClaude]]:
    def ask(text: str = "What goes with it?", **route: object) -> tuple[tuple, FakeClaude]:
        question = queue.ask(text)
        fake = FakeClaude(replies(router=[ADVICE | route], writer=[cited("Many people add a candle.")]))
        with queue.connect() as connection:
            queue.worker(fake, products=Products(graph.connect())).step(connection)
        return queue.read(question), fake

    return ask


def sent(fake: FakeClaude) -> str:
    return str(fake.sent_to("writer")[0]["messages"][0]["content"])


def test_pairs_are_ordered_by_likeness_and_not_by_popularity():
    everyone = [(customer, "BAG") for customer in range(200)]
    few = [(customer, product) for customer in range(MIN_CUSTOMERS) for product in ("CUP", "TEA")]
    found = {(pair.one, pair.other): pair for pair in pairs(everyone + few)}
    assert found["CUP", "TEA"].likeness == 1
    assert found["CUP", "TEA"].customers == MIN_CUSTOMERS
    assert found["BAG", "CUP"].likeness == pytest.approx(np.sqrt(MIN_CUSTOMERS / 200), abs=1e-3)


def test_what_fewer_customers_bought_is_left_out():
    assert pairs([(c, p) for c in range(MIN_CUSTOMERS - 1) for p in ("A", "B")]) == []


def test_a_product_in_the_question_is_found_by_name(advise: Callable):
    (state, *_), fake = advise("What goes with a red lamp?", products=["red lamp"])
    assert state == "answered"
    assert "Customers who bought RED LAMP also bought WAX CANDLE: 30 customers bought both." in sent(fake)
    assert "BIG RUG: 25 customers" in sent(fake)
    assert "SECRET" not in sent(fake)


def test_without_a_product_the_newest_order_decides(advise: Callable):
    _, fake = advise()
    assert "also bought WAX CANDLE" in sent(fake)


def test_products_that_the_customer_has_are_not_advised(graph: Graph):
    found = Products(graph.connect()).bought_with(["90001"], ["90001", "90002"], private=True)
    assert [item.lines for item in found] == [
        ("Customers who bought RED LAMP also bought BIG RUG: 25 customers bought both.",)
    ]


def test_support_gets_advice_for_the_customer_in_the_question(queue: Queue, graph: Graph):
    """agent-1 may also see customer 3, whose newest order is a rug."""
    queue.ask("What goes with the last order?", 1, subject="agent-1", role="support")
    fake = FakeClaude(replies(router=[ADVICE]))
    with queue.connect() as connection:
        queue.worker(fake, products=Products(graph.connect())).step(connection)
    assert "Customers who bought RED LAMP" in sent(fake)
    assert "Customers who bought BIG RUG" not in sent(fake)


def test_unknown_products_end_in_the_customers_own_order(advise: Callable):
    _, fake = advise(products=["zzzz"])
    assert "also bought WAX CANDLE" in sent(fake)


@pytest.mark.parametrize(
    "name", ["*", "@name:{x}", "lamp) | (rug", "-lamp", "'", '"', "%%%", "\\", "}) MATCH (n) DELETE n //", "a" * 5000]
)
def test_names_are_only_words_for_the_search(graph: Graph, name: str):
    assert len(Products(graph.connect()).named(name)) <= 3


def test_the_graph_knows_no_customers(graph: Graph):
    stored = graph.connect().select_graph("products")
    assert stored.ro_query("MATCH (n) RETURN DISTINCT labels(n)").result_set == [[["Product"]]]
    assert stored.ro_query("MATCH ()-[r]->() RETURN DISTINCT type(r)").result_set == [["BOUGHT_WITH"]]
    assert stored.ro_query("MATCH (n) UNWIND keys(n) AS k RETURN DISTINCT k ORDER BY k").result_set == [
        ["code"],
        ["name"],
    ]


@pytest.mark.parametrize(
    "command",
    [
        ("GRAPH.QUERY", "products", "MATCH (n) DELETE n"),
        ("GRAPH.RO_QUERY", "other", "MATCH (n) RETURN n"),
        ("GRAPH.DELETE", "products"),
        ("CONFIG", "GET", "*"),
        ("ACL", "LIST"),
        ("KEYS", "*"),
        ("EVAL", "return 1", "0"),
        ("MODULE", "LIST"),
        ("SHUTDOWN",),
    ],
)
def test_the_agents_can_only_read_the_products(graph: Graph, command: tuple):
    with pytest.raises(NoPermissionError):
        graph.connect().connection.execute_command(*command)


def test_reading_cannot_write(graph: Graph):
    with pytest.raises(ResponseError):
        graph.connect().select_graph("products").ro_query("CREATE (:Product {code: 'X'})")


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"GRAPH_CA_FILE": "db.crt"}, "CERTIFICATE_VERIFY_FAILED"),
        ({"GRAPH_HOST": "127.0.0.1"}, "certificate is not valid for"),
        ({"GRAPH_PASSWORD_FILE": "db_api_password"}, "invalid username-password"),
        ({"GRAPH_USER": "default"}, "invalid username-password"),
    ],
)
def test_a_connection_needs_the_right_server_and_login(graph: Graph, changed: dict[str, str], reason: str):
    files = {name: str(graph.credentials / value) for name, value in changed.items() if name.endswith("_FILE")}
    with pytest.raises(RedisError, match=reason):
        graph.connect(**(changed | files))


def test_the_server_refuses_connections_without_encryption(graph: Graph):
    with pytest.raises(RedisError):
        Redis(host="localhost", port=graph.port, socket_timeout=5).ping()


def test_the_server_opens_one_port(graph: Graph):
    sockets = docker("exec", graph.name, "cat", "/proc/net/tcp", "/proc/net/tcp6")
    listening = {line.split()[1].rsplit(":")[-1] for line in sockets.splitlines() if " 0A " in line}
    assert {int(port, 16) for port in listening} == {6379}


def test_a_lost_graph_is_a_failure_and_not_an_answer(queue: Queue):
    class Lost:
        def named(self, text: str) -> list[str]:  # noqa: ARG002
            raise GraphUnavailable(Unreachable.__name__)

    question = queue.ask()
    with queue.connect() as connection:
        queue.worker(FakeClaude(replies(router=[ADVICE | {"products": ["lamp"]}])), products=Lost()).step(connection)
    assert queue.read(question)[:4] == ("failed", None, [], "ConnectionError")
