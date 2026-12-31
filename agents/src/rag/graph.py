"""Which products are bought by the same customers, as a graph in FalkorDB.

It holds products only. Nothing in it says who bought what, so there is nothing to keep apart per caller.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import psycopg
from falkordb import FalkorDB
from redis.exceptions import RedisError

from rag.evidence import Evidence

_NAME = "products"
# A pair is kept only if this many customers bought both, so that it describes a habit and not a person.
MIN_CUSTOMERS = 20
_NEIGHBORS = 10


class GraphUnavailable(Exception):
    """The graph did not answer."""


@dataclass(frozen=True)
class Pair:
    one: str
    other: str
    customers: int
    # 1 means that everyone who bought one also bought the other.
    likeness: float


def connect() -> FalkorDB:
    """Uses the GRAPH_* variables. The password comes from a file, as for PostgreSQL."""
    return FalkorDB(
        host=os.environ["GRAPH_HOST"],
        port=int(os.environ.get("GRAPH_PORT", "6379")),
        username=os.environ["GRAPH_USER"],
        password=Path(os.environ["GRAPH_PASSWORD_FILE"]).read_text().strip(),
        ssl=True,
        ssl_ca_certs=os.environ["GRAPH_CA_FILE"],
        ssl_check_hostname=True,  # This client leaves it off.
        socket_timeout=10,
        socket_connect_timeout=5,
    )


def pairs(purchases: list[tuple[int, str]]) -> list[Pair]:
    """The closest products of each product, from (customer, product) rows."""
    customers = {customer: row for row, customer in enumerate(dict.fromkeys(c for c, _ in purchases))}
    products = list(dict.fromkeys(product for _, product in purchases))
    column = {product: index for index, product in enumerate(products)}
    bought = np.zeros((len(customers), len(products)), dtype=np.float32)
    for customer, product in purchases:
        bought[customers[customer], column[product]] = 1
    # shortcut: compares every product with every other in memory, move to batches above about 20,000 products.
    both = bought.T @ bought
    each = np.sqrt(np.diag(both))
    likeness = both / np.outer(each, each)
    likeness[both < MIN_CUSTOMERS] = 0
    np.fill_diagonal(likeness, 0)
    found = {}
    for one, row in enumerate(likeness):
        for other in np.argsort(-row, kind="stable")[:_NEIGHBORS]:
            if row[other] > 0:
                first, second = sorted((one, int(other)))
                found[first, second] = Pair(
                    products[first], products[second], int(both[one, other]), round(float(row[other]), 4)
                )
    return list(found.values())


def load(connection: psycopg.Connection, database: FalkorDB) -> tuple[int, int]:
    """Builds the graph from PostgreSQL and then puts it in place of the old one."""
    # Codes of real products start with five digits. Others stand for postage, fees and corrections.
    names = dict(
        connection.execute(
            "SELECT code, description FROM app.products WHERE description <> '' AND code ~ '^[0-9]{5}'"
        ).fetchall()
    )
    purchases = connection.execute(
        "SELECT DISTINCT o.customer_id, i.product_code FROM app.order_items AS i"
        " JOIN app.orders AS o ON o.id = i.order_id WHERE NOT o.cancelled AND i.quantity > 0"
    ).fetchall()
    found = [pair for pair in pairs(purchases) if pair.one in names and pair.other in names]
    used = sorted({code for pair in found for code in (pair.one, pair.other)})
    new = database.select_graph(f"{_NAME}:new")
    if new.name in database.list_graphs():
        new.delete()
    new.query("CREATE INDEX FOR (p:Product) ON (p.code)")
    new.query("CREATE FULLTEXT INDEX FOR (p:Product) ON (p.name)")
    new.query(
        "UNWIND $rows AS row CREATE (:Product {code: row[0], name: row[1]})", {"rows": [[c, names[c]] for c in used]}
    )
    for start in range(0, len(found), 5000):
        rows = [[p.one, p.other, p.customers, p.likeness] for p in found[start : start + 5000]]
        new.query(
            "UNWIND $rows AS row MATCH (a:Product {code: row[0]}), (b:Product {code: row[1]})"
            " CREATE (a)-[:BOUGHT_WITH {customers: row[2], likeness: row[3]}]->(b)",
            {"rows": rows},
        )
    database.connection.rename(new.name, _NAME)
    return len(used), len(found)


class Products:
    def __init__(self, database: FalkorDB):
        self._graph = database.select_graph(_NAME)

    def _ask(self, query: str, values: dict) -> list[list]:
        try:
            return self._graph.ro_query(query, values, timeout=3000).result_set
        except RedisError as error:
            raise GraphUnavailable(type(error).__name__) from error

    def named(self, text: str) -> list[str]:
        """Codes of the products whose name has all these words, best first."""
        # Only words are passed on, because the search has its own query language.
        words = re.findall(r"[a-z0-9]+", text.lower())[:8]
        if not words:
            return []
        rows = self._ask(
            "CALL db.idx.fulltext.queryNodes('Product', $words) YIELD node, score"
            " RETURN node.code ORDER BY score DESC, node.code LIMIT 3",
            {"words": " ".join(words)},
        )
        return [code for (code,) in rows]

    def bought_with(self, codes: list[str], already: list[str], *, private: bool) -> list[Evidence]:
        """What the customers who bought these products also bought."""
        rows = self._ask(
            "MATCH (p:Product)-[b:BOUGHT_WITH]-(other:Product) WHERE p.code IN $codes AND NOT other.code IN $already"
            " RETURN p.code, p.name, other.name, b.customers ORDER BY b.likeness DESC, other.code LIMIT 12",
            {"codes": codes, "already": already},
        )
        lines: dict[tuple[str, str], list[str]] = {}
        for code, name, other, customers in rows:
            lines.setdefault((code, name), []).append(
                f"Customers who bought {name} also bought {other}: {customers} customers bought both."
            )
        return [
            Evidence(f"product:{code}", f"Bought together with {name}", tuple(found), private=private)
            for (code, name), found in lines.items()
        ]
