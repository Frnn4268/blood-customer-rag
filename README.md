# Blood Customer RAG

A multi-agent retrieval platform that answers questions about customers, orders and support
policies. The public API is written in [Blood](https://github.com/anomalyco/blood), the agents run
on LangGraph, and answers come from Claude.

```mermaid
flowchart LR
  U[Client] -->|HTTPS and token| E[Envoy gateway]
  E -->|may this role?| O[OPA]
  E --> B[Blood API]
  B --> P[(PostgreSQL and pgvector)]
  A[LangGraph agents] -->|take questions| P
  A --> G[(Product graph)]
  A --> X[Exit proxy] --> C[Claude]
  B & A & E -.-> T[Metrics, logs and traces]
```

## What it does

- **Answers with citations, or says that it does not know.** A router plans, a grader looks for enough evidence, a
  writer cites it, and three judges have to agree.
- **Keeps customers apart.** The gateway decides by role and PostgreSQL by row, so a model that obeys an attacker sees
  no more than the person who asked.
- **Leaves actions to people.** Agents have no tools. They write down a request, and support staff decide.
- **Lets editors add policies,** and uses each one only after a second editor approved it.
- **Measures itself.** Latency, tokens, cost and results of every question, in Grafana and Metabase.
- **Runs on a laptop,** and is described for Kubernetes and AWS.

## Run it locally

You need Docker with 5 GB of memory, [uv](https://docs.astral.sh/uv/) and OpenSSL.

```sh
make up
make data
TOKEN=$(cd tests && uv run identity.py analyst)
curl --cacert .local/credentials/gateway.crt -H "Authorization: Bearer $TOKEN" \
  https://localhost:8443/v1/reports/sales-by-country
```

The API documentation is at <https://localhost:8443/docs/>. `make down` stops everything.
`make observe` also starts [dashboards, traces and logs](docs/operations/observability.md), and `make reports` starts
Metabase with cost and sales.
`make up` creates its own passwords and certificate in `.local/`. They are not secrets worth
protecting, and Git ignores them.

### Ask a question

This needs an Anthropic API key and costs money. Put the key in `secrets/anthropic_api_key`, which Git ignores,
and run `make up` again. Set a spending limit in the Anthropic console too.

```sh
TOKEN=$(cd tests && uv run identity.py customer 12347)
curl --cacert .local/credentials/gateway.crt -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"question": "How long do I have to return a lamp?"}' \
  -i https://localhost:8443/v1/customers/12347/questions
```

The answer appears at the address in `location`. Without a key, the API refuses questions with 503, and everything else
works.

## Before production

Read [project status](docs/status.md): what is proven, and what you have to provide and where it goes.

## Documentation

| Topic | Page |
|---|---|
| How it works, with diagrams | [Architecture](docs/architecture.md) |
| What is proven, and what you provide | [Project status](docs/status.md) |
| Attacks and what stops them | [Threat model](docs/security/threat-model.md), [security policy](SECURITY.md) |
| Adding policies, with a second editor | [Documents](docs/operations/documents.md) |
| Dashboards, traces, cost | [Observability](docs/operations/observability.md) |
| Kubernetes | [Deployment](deploy/README.md) |
| AWS: cost, first installation, restoring | [Running on AWS](docs/operations/aws.md) |
| Where personal data is, and deleting it | [Personal data](docs/operations/personal-data.md) |
| Each part | [API](api/README.md), [agents](agents/README.md), [database](db/README.md), [data](data/README.md) |
| Why it is built this way | [Decisions](docs/adr/README.md), [plan](docs/PLAN.md) |
| Working on it | [Contributing](CONTRIBUTING.md), [licenses](docs/licenses.md) |
