"""What an answer may be based on: policy sections and the caller's own orders."""

import re
from dataclasses import dataclass

import psycopg

from rag.search import Passage

ORDER_ID = re.compile(r"^C?[0-9]{4,8}$")
MAX_ORDERS = 3
_RECENT = 10
_MAX_LINES = 40


@dataclass(frozen=True)
class Evidence:
    id: str
    title: str
    # Claude cites whole lines, so each one should be able to stand alone.
    lines: tuple[str, ...]
    private: bool = False

    def block(self) -> dict:
        return {
            "type": "search_result",
            "source": self.id,
            "title": self.title,
            "content": [{"type": "text", "text": line} for line in self.lines],
            "citations": {"enabled": True},
        }


def from_passage(passage: Passage) -> Evidence:
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z\"])", passage.content)
    return Evidence(f"policy:{passage.id}", passage.title, tuple(s.strip() for s in sentences if s.strip()))


def _money(value: object) -> str:
    return f"£{value:,.2f}"


def recent_orders(cursor: psycopg.Cursor, customer: int) -> list[Evidence]:
    """Names and addresses are left out, because no answer needs them."""
    cursor.execute(
        "SELECT id, placed_at::date, cancelled, total FROM app.order_summaries WHERE customer_id = %s"
        " ORDER BY placed_at DESC, id DESC LIMIT %s",
        (customer, _RECENT),
    )
    lines = tuple(
        f"Order {order} was placed on {day}, is {'a cancellation' if cancelled else 'not cancelled'}"
        f" and has a total of {_money(total)}."
        for order, day, cancelled, total in cursor.fetchall()
    )
    return [Evidence(f"orders:{customer}", f"The {len(lines)} newest orders", lines, private=True)] if lines else []


def bought_products(cursor: psycopg.Cursor, customer: int) -> tuple[list[str], list[str]]:
    """Product codes of the newest order, and of every order."""
    cursor.execute(
        "SELECT i.product_code, o.id = first_value(o.id) OVER (ORDER BY o.placed_at DESC, o.id DESC)"
        " FROM app.orders AS o JOIN app.order_items AS i ON i.order_id = o.id"
        " WHERE o.customer_id = %s AND NOT o.cancelled",
        (customer,),
    )
    rows = cursor.fetchall()
    return sorted({code for code, newest in rows if newest}), sorted({code for code, _ in rows})


def open_orders(cursor: psycopg.Cursor, customer: int, orders: list[str]) -> list[str]:
    """The orders in the list that belong to this customer and are not cancelled."""
    cursor.execute(
        "SELECT id FROM app.orders WHERE customer_id = %s AND NOT cancelled AND id = ANY(%s) ORDER BY id LIMIT %s",
        (customer, orders, MAX_ORDERS),
    )
    return [order for (order,) in cursor.fetchall()]


def order_details(cursor: psycopg.Cursor, customer: int, orders: list[str]) -> list[Evidence]:
    """Orders of other customers come back empty, exactly like orders that do not exist.

    The customer is compared here too, because a support agent may see several customers and an answer
    must never mix them.
    """
    found = []
    for order in [o for o in orders if ORDER_ID.match(o)][:MAX_ORDERS]:
        cursor.execute(
            "SELECT placed_at::date, cancelled, total FROM app.order_summaries WHERE id = %s AND customer_id = %s",
            (order, customer),
        )
        if not (summary := cursor.fetchone()):
            continue
        day, cancelled, total = summary
        cursor.execute(
            "SELECT p.description, i.quantity, i.unit_price, count(*) OVER () FROM app.order_items AS i"
            " JOIN app.products AS p ON p.code = i.product_code WHERE i.order_id = %s ORDER BY i.line LIMIT %s",
            (order, _MAX_LINES),
        )
        items = cursor.fetchall()
        lines = [
            f"Order {order} was placed on {day} and is {'a cancellation' if cancelled else 'not cancelled'}.",
            f"The total of order {order} is {_money(total)}.",
            *(
                f"Order {order} contains {quantity} x {name} at {_money(price)} each."
                for name, quantity, price, _ in items
            ),
        ]
        if items and items[0][3] > len(items):
            lines.append(f"Order {order} has {items[0][3] - len(items)} more lines that are not shown.")
        found.append(Evidence(f"order:{order}", f"Order {order}", tuple(lines), private=True))
    return found
