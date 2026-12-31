# Ingestion, search and agents

Python package `rag`. The agents arrive in phase 3.

| Module | Purpose |
|---|---|
| `knowledge` | Inspects a Markdown document and splits it into sections |
| `retail` | Turns the sales dataset into customers, products and orders |
| `ingest` | Loads both: `make data` |
| `models` | Runs the embedding model locally |
| `search` | Finds the sections that can answer a question, among those the caller may read |
| `database` | Connects with verified TLS and tells PostgreSQL who is asking |

## Rules

- Search runs inside `acting_for(connection, caller)`. Without a caller, PostgreSQL returns nothing.
- Documents are untrusted. Hidden characters and HTML are refused, and suspicious wording is reported to the
  person who reviews the document.
- The containers cannot reach the internet, and ONNX Runtime's usage reports to Microsoft are turned off.
