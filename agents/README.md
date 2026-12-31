# Ingestion, search and agents

Python package `rag`. The agents do not have an HTTP service yet.

| Module | Purpose |
|---|---|
| `knowledge` | Inspects a Markdown document and splits it into sections |
| `retail` | Turns the sales dataset into customers, products and orders |
| `ingest` | Loads both: `make data` |
| `models` | Runs the embedding model locally |
| `search` | Finds the sections that can answer a question, among those the caller may read |
| `answering` | The team of agents that answers one question, as a LangGraph graph |
| `claude` | Calls Claude, with limits and a record of tokens and cost |
| `prompts` | The instructions of each agent |
| `evidence` | What an answer may be based on: policies and the caller's orders |
| `checks` | Checks citations and refuses links, HTML and email addresses |
| `database` | Connects with verified TLS and tells PostgreSQL who is asking |

## Rules

- Agents have no tools. They return data, and this code decides what to read. See
  [ADR 0007](../docs/adr/0007-agents-without-tools.md).
- Nothing here imitates Claude. The stand-in for tests is in `tests/agents`.
- Search runs inside `acting_for(connection, caller)`. Without a caller, PostgreSQL returns nothing.
- Documents are untrusted. Hidden characters and HTML are refused, and suspicious wording is reported to the
  person who reviews the document.
- The containers cannot reach the internet, and ONNX Runtime's usage reports to Microsoft are turned off.
