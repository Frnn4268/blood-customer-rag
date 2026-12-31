from datetime import datetime

from database import Database
from rag import retail


def row(invoice, code, quantity=1, when=datetime(2010, 7, 1, 12, 0), customer=1.0, country="Malta", price=2.5):
    return [invoice, code, "LAMP", float(quantity), when, price, customer, country]


def test_invoices_repeated_in_both_sheets_count_once():
    first = [row(1.0, "A"), row(2.0, "A")]
    second = [row(2.0, "A"), row(2.0, "B")]
    shop = retail.build([first, second])
    assert sorted(shop.items) == [("1", 1, "A", 1, "2.5000"), ("2", 1, "A", 1, "2.5000"), ("2", 2, "B", 1, "2.5000")]


def test_rows_that_are_not_customer_sales_are_skipped():
    shop = retail.build([[row(1.0, "A", customer=""), row(2.0, "TEST001"), row("C3", 85048.0, quantity=-1)]])
    assert list(shop.orders) == ["C3"]
    assert shop.orders["C3"][2], "invoices that start with C are cancellations"
    assert list(shop.products) == ["85048"]


def test_times_are_british_and_the_first_one_counts():
    shop = retail.build([[row(1.0, "A", when=datetime(2010, 7, 1, 12, 5)), row(1.0, "B")]])
    assert shop.orders["1"][1].isoformat() == "2010-07-01T12:00:00+01:00"


def test_the_newest_order_decides_the_country():
    older = row(1.0, "A", when=datetime(2010, 1, 1), country="Malta")
    newer = row(2.0, "A", when=datetime(2011, 1, 1), country="Peru")
    assert retail.build([[newer, older]]).customers == {1: "Peru"}


def test_invented_people_are_stable_and_clearly_not_real():
    people = {retail.invented_person(number) for number in range(12346, 18288)}
    assert len(people) == 18288 - 12346
    assert all(email.endswith("@example.com") for _, email in people)
    assert retail.invented_person(12347) == ("Quinn Hart", "customer12347@example.com")


def test_loading_twice_changes_nothing(database: Database):
    shop = retail.build([[row(9001.0, "NEW'); DROP TABLE x", customer=9001.0), row(9001.0, "B", customer=9001.0)]])
    counts = []
    for _ in range(2):
        with database.session("ingest") as connection:
            retail.store(connection, shop)
            connection.commit()
            counts.append(connection.execute("SELECT count(*), sum(quantity) FROM app.order_items").fetchone())
    assert counts[0] == counts[1]
