"""Who can touch the queue of questions, checked directly in SQL."""

import psycopg
import pytest
from database import Database

ANA = {"subject": "ana", "role": "customer", "customer_id": 1}
ASK = "INSERT INTO chat.questions (customer_id, question) VALUES (%s, 'Hi') RETURNING id"


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO chat.questions (customer_id, question) VALUES (2, 'Hi')",
        "INSERT INTO chat.questions (customer_id, question, subject) VALUES (1, 'Hi', 'beto')",
        "INSERT INTO chat.questions (customer_id, question, state) VALUES (1, 'Hi', 'running')",
        "UPDATE chat.questions SET answer = 'x'",
        "DELETE FROM chat.questions",
        "SELECT reason FROM chat.questions",
        "SELECT * FROM chat.model_calls",
        "INSERT INTO chat.workers VALUES ('fake', now())",
    ],
)
def test_the_api_can_only_ask_and_read(database: Database, statement: str):
    with database.session("api", **ANA) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO chat.questions (customer_id, question) VALUES (1, 'Hi')",
        "UPDATE chat.questions SET customer_id = 2",
        "UPDATE chat.questions SET subject = 'ana'",
        "UPDATE chat.questions SET question = 'other'",
        "UPDATE chat.model_calls SET cost_usd = 0",
        "DELETE FROM chat.model_calls",
    ],
)
def test_the_agents_cannot_change_who_asked_or_what_it_cost(database: Database, statement: str):
    with database.session("agents", **ANA) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(statement)


def test_ingestion_has_nothing_to_do_with_questions(database: Database):
    with database.session("ingest") as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT count(*) FROM chat.questions")


def test_finished_questions_disappear_for_the_agents_until_they_are_old(database: Database):
    with database.session("api", **ANA) as connection:
        question = connection.execute(ASK, (1,)).fetchone()[0]
        connection.commit()
    count = "SELECT count(*) FROM chat.questions WHERE id = %s"
    remove = "DELETE FROM chat.questions WHERE id = %s"
    with database.session("agents") as connection:
        assert connection.execute(count, (question,)).fetchone()[0] == 1, "it is waiting"
        assert connection.execute(remove, (question,)).rowcount == 0
    database.admin(f"UPDATE chat.questions SET state = 'failed', finished_at = now() WHERE id = '{question}'")
    with database.session("agents") as connection:
        assert connection.execute(count, (question,)).fetchone()[0] == 0
    database.admin(f"UPDATE chat.questions SET created_at = now() - interval '91 days' WHERE id = '{question}'")
    with database.session("agents") as connection:
        assert connection.execute(remove, (question,)).rowcount == 1
