# Ingestion, search and agents

Python package `rag`, and two images: `agents` answers questions, and `ingest` loads the data.

| Module | Purpose |
|---|---|
| `knowledge` | Inspects a Markdown document and splits it into sections |
| `retail` | Turns the sales dataset into customers, products and orders |
| `graph` | Finds products that the same customers buy, in FalkorDB |
| `ingest` | Loads all of it: `make data` |
| `documents` | Inspects what editors send, and publishes what a second one approved. A service of its own |
| `models` | Runs the embedding model locally |
| `search` | Finds the sections that can answer a question, among those the caller may read |
| `worker` | Takes questions from PostgreSQL and stores the answers. It opens no port |
| `privacy` | Masks email addresses, phone numbers and card numbers before Claude sees them |
| `answering` | The team of agents that answers one question, as a LangGraph graph |
| `claude` | Calls Claude, with limits and a record of tokens and cost |
| `prompts` | The instructions of each agent |
| `evidence` | What an answer may be based on: policies and the caller's orders |
| `checks` | Checks citations and refuses links, HTML and email addresses |
| `telemetry` | Reports traces and metrics, never texts |
| `database` | Connects with verified TLS and tells PostgreSQL who is asking |

## Rules

- Agents have no tools. They return data, and this code decides what to read. See
  [ADR 0007](../docs/adr/0007-agents-without-tools.md).
- The agent service reaches both databases and, through a proxy, Anthropic. Nothing else. See
  [ADR 0008](../docs/adr/0008-questions-wait-in-postgresql.md).
- Logs never hold the text of a question or an answer. LangSmith and ONNX Runtime's reports are turned off.
- Nothing here imitates Claude. The stand-in for tests is in `tests/agents`.
- Search runs inside `acting_for(connection, caller)`. Without a caller, PostgreSQL returns nothing.
- A conversation is the last three questions of one person about one customer, within 30 minutes. It helps to
  understand a question, and is never evidence for an answer.
- Documents are untrusted. Hidden characters and HTML are refused, and suspicious wording is reported to the
  person who reviews the document. See [documents](../docs/operations/documents.md).

## Measuring real answers

`make verify-live` asks real Claude 35 questions and shows 13 known answers to the judges. It needs a key, asks
before it starts, costs about 2 US dollars (an estimate) and stops near `MAX_USD` (3 by default).

- The questions take the same way as real ones, on a temporary database with invented customers.
- Code compares the answers with expected facts, sources and requests. No model grades another one.
- For the judges, it compares each one alone, a majority, and the rule that is in use: all must agree.
- The cases are in `data/evaluation`. They are few, so one more or one less mistake is not a trend.

Run it after a change to a prompt or a model.

## Settings of the agent service

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY_FILE` | required | File with the key. While it is empty, the service waits |
| `HTTPS_PROXY` | - | The proxy that leads to Anthropic |
| `DAILY_BUDGET_USD` | `5` | No new question is taken once a day (UTC) has cost this much |
| `PARALLEL_QUESTIONS` | `2` | Questions answered at the same time |
| `DB_HOST`, `DB_USER`, `DB_NAME`, `DB_PASSWORD_FILE` | required | Database connection |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | - | Where traces and metrics go. Without it, nothing is sent |
| `DB_CA_FILE` | system | Certificate that the database must present |
| `GRAPH_HOST`, `GRAPH_USER`, `GRAPH_PASSWORD_FILE`, `GRAPH_CA_FILE` | required | FalkorDB connection |
