"""Loads the Online Retail II dataset as customers, products and orders.

The dataset has only customer numbers. Names and email addresses are invented here from the number.
"""

import io
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from python_calamine import CalamineWorkbook

_LONDON = ZoneInfo("Europe/London")
_BATCH = 10_000

_FIRST = (
    "Alex", "Avery", "Blake", "Cameron", "Casey", "Charlie", "Dakota", "Drew", "Eden", "Elliot", "Emerson",
    "Finley", "Frankie", "Harper", "Hayden", "Jamie", "Jesse", "Jordan", "Jules", "Kai", "Kendall", "Lane",
    "Logan", "Marley", "Morgan", "Parker", "Quinn", "Reese", "Riley", "Robin", "Rowan", "Sage", "Sam",
    "Sidney", "Skyler", "Taylor", "Toni",
)  # fmt: skip
_LAST = (
    "Abbey", "Birch", "Brook", "Carter", "Dale", "Ellis", "Field", "Forrest", "Garner", "Hart", "Hollis", "Ives",
    "Jarvis", "Keene", "Lake", "Marsh", "Mercer", "Nash", "Oakes", "Pike", "Quill", "Reed", "Shaw", "Stone",
    "Thorne", "Underhill", "Vale", "Ward", "West", "Winter", "Yates",
)  # fmt: skip


@dataclass
class Shop:
    customers: dict[int, str] = field(default_factory=dict)  # number -> country
    products: dict[str, str] = field(default_factory=dict)  # code -> description
    orders: dict[str, tuple[int, datetime, bool]] = field(default_factory=dict)
    items: list[tuple[str, int, str, int, str]] = field(default_factory=list)


def invented_person(customer: int) -> tuple[str, str]:
    # 37 and 31 share no factor, so nearby numbers get different combinations.
    name = f"{_FIRST[customer % len(_FIRST)]} {_LAST[customer % len(_LAST)]}"
    return name, f"customer{customer}@example.com"


def _text(value: object) -> str:
    """The workbook stores codes such as 85048 as numbers."""
    return str(int(value)) if isinstance(value, float) else str(value).strip()


def read(archive: Path) -> list[list[list]]:
    with zipfile.ZipFile(archive) as zipped:
        workbook = CalamineWorkbook.from_filelike(io.BytesIO(zipped.read("online_retail_II.xlsx")))
    return [workbook.get_sheet_by_name(name).to_python()[1:] for name in workbook.sheet_names]


def _without_overlap(sheets: list[list[list]]) -> Iterator[list]:
    """The two sheets repeat 1,088 invoices from December 2010. Each one is read from its last sheet."""
    later: set[str] = set()
    for sheet in reversed(sheets):
        yield from (row for row in sheet if _text(row[0]) not in later)
        later |= {_text(row[0]) for row in sheet}


def build(sheets: list[list[list]]) -> Shop:
    """Skips rows without a customer, which are cash sales and stock corrections, and test products."""
    shop = Shop()
    lines: dict[str, int] = {}
    newest: dict[int, datetime] = {}
    for invoice, code, description, quantity, placed, price, customer, country in _without_overlap(sheets):
        order, product = _text(invoice), _text(code)
        if customer == "" or product.startswith("TEST"):
            continue
        number, moment = int(customer), placed.replace(tzinfo=_LONDON)
        # A few customers moved. The newest order says where they live.
        if number not in newest or moment > newest[number]:
            newest[number], shop.customers[number] = moment, country
        shop.products.setdefault(product, _text(description))
        # The minutes differ within 65 invoices, so the first one counts.
        started = min(moment, shop.orders[order][1]) if order in shop.orders else moment
        shop.orders[order] = (number, started, order.startswith("C"))
        lines[order] = lines.get(order, 0) + 1
        shop.items.append((order, lines[order], product, int(quantity), f"{price:.4f}"))
    return shop


def _insert(cursor: psycopg.Cursor, table: str, types: tuple[str, ...], rows: Iterable[tuple]) -> None:
    """Sends columns as arrays. COPY would be the usual way, but it does not work with row policies."""
    columns = ", ".join(f"%s::{kind}[]" for kind in types)
    for batch in batched(rows, _BATCH, strict=False):
        cursor.execute(
            f"INSERT INTO app.{table} SELECT * FROM unnest({columns}) ON CONFLICT DO NOTHING",  # noqa: S608
            [list(column) for column in zip(*batch, strict=True)],
        )


def store(connection: psycopg.Connection, shop: Shop) -> None:
    """Adds what is missing, so running it again changes nothing."""
    with connection.transaction(), connection.cursor() as cursor:
        people = ((number, *invented_person(number), country) for number, country in shop.customers.items())
        _insert(cursor, "customers", ("bigint", "text", "text", "text"), people)
        _insert(cursor, "products", ("text", "text"), shop.products.items())
        orders = ((order, *values) for order, values in shop.orders.items())
        _insert(cursor, "orders", ("text", "bigint", "timestamptz", "boolean"), orders)
        _insert(cursor, "order_items", ("text", "integer", "text", "integer", "numeric"), shop.items)
