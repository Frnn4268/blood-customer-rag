#!/usr/bin/env python3
"""Prepares a new Metabase: its administrator, the connection to the reporting views, and one dashboard.

Usage: setup-metabase.py URL FOLDER_WITH_CREDENTIALS. A Metabase that already has an administrator is left as it is.
"""

import json
import sys
import urllib.request
from pathlib import Path

ADMIN = "admin@example.com"

# Title, kind of chart, axes, width, and query. Every query reads one view.
CARDS = [
    ("Cost by day and agent", "bar", (["day", "agent"], ["usd"]), 12,
     "SELECT day, agent, sum(cost_usd) AS usd FROM reporting.usage_by_day GROUP BY 1, 2 ORDER BY 1"),
    ("Cost by model", "row", (["model"], ["usd"]), 12,
     "SELECT model, sum(cost_usd) AS usd FROM reporting.usage_by_day GROUP BY 1 ORDER BY 2 DESC"),
    ("Results of the questions", "bar", (["day", "state"], ["questions"]), 12,
     "SELECT day, state, sum(questions) AS questions FROM reporting.questions_by_day GROUP BY 1, 2 ORDER BY 1"),
    ("Why a question had no answer", "table", None, 12,
     "SELECT reason, sum(questions) AS questions FROM reporting.questions_by_day WHERE state <> 'answered'"
     " GROUP BY 1 ORDER BY 2 DESC"),
    ("Customers that cost the most", "table", None, 12,
     "SELECT customer_id, questions, cost_usd FROM reporting.cost_by_customer ORDER BY cost_usd DESC LIMIT 20"),
    ("Sales by country", "table", None, 12,
     "SELECT country, customers, orders, revenue FROM reporting.sales_by_country ORDER BY revenue DESC"),
]  # fmt: skip


class Metabase:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.session = ""

    def call(self, method: str, path: str, body: object = None) -> dict:
        request = urllib.request.Request(  # noqa: S310 - the address comes from whoever runs this
            f"{self.url}/api/{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"content-type": "application/json", "x-metabase-session": self.session},
        )  # fmt: skip
        with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310
            return json.loads(response.read() or b"{}")


def prepare(metabase: Metabase, credentials: Path) -> str:
    """Returns what was done, in words."""
    properties = metabase.call("GET", "session/properties")
    if properties["has-user-setup"]:
        return "Metabase was already prepared."
    password = (credentials / "metabase_admin_password").read_text().strip()
    metabase.session = metabase.call("POST", "setup", {
        "token": properties["setup-token"],
        "user": {"email": ADMIN, "password": password, "first_name": "Local", "last_name": "Admin"},
        "prefs": {"site_name": "Customer questions", "allow_tracking": False},
    })["id"]  # fmt: skip
    database = metabase.call("POST", "database", {
        "engine": "postgres", "name": "Reports", "details": {
            "host": "db", "port": 5432, "dbname": "app", "user": "reports",
            "password": (credentials / "db_reports_password").read_text().strip(),
            "ssl": True, "ssl-mode": "verify-full",
            "ssl-root-cert-options": "local", "ssl-root-cert-path": "/run/secrets/db.crt",
            # The views have numbers only for the roles that may see them.
            "advanced-options": True, "additional-options": "options=-c%20app.role=analyst",
            "schema-filters-type": "inclusion", "schema-filters-patterns": "reporting",
        },
    })["id"]  # fmt: skip
    placed = []
    for position, (title, kind, axes, width, query) in enumerate(CARDS):
        look = (
            {"graph.dimensions": axes[0], "graph.metrics": axes[1], "stackable.stack_type": "stacked"} if axes else {}
        )
        card = metabase.call("POST", "card", {
            "name": title, "display": kind, "visualization_settings": look,
            "dataset_query": {"type": "native", "database": database, "native": {"query": query}},
        })  # fmt: skip
        placed.append({
            "id": -1 - position, "card_id": card["id"], "size_x": width, "size_y": 7,
            "col": position % 2 * 12, "row": position // 2 * 7,
        })  # fmt: skip
    board = metabase.call("POST", "dashboard", {"name": "Cost and results"})
    metabase.call("PUT", f"dashboard/{board['id']}", {"dashcards": placed})
    return f"Sign in at {metabase.url}/dashboard/{board['id']} as {ADMIN}."


if __name__ == "__main__":
    print(prepare(Metabase(sys.argv[1]), Path(sys.argv[2])))
