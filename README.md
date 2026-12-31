# Blood Customer RAG

A multi-agent retrieval platform that answers questions about customers, orders and support
policies. The public API is written in [Blood](https://github.com/anomalyco/blood), the agents run
on LangGraph, and answers come from Claude.

> **Status: complete for local use, never deployed, and never run with real Claude.** Blood is pre-alpha and its
> cryptography is unaudited. The [architecture](docs/architecture.md) explains how the design contains that risk. An
> independent security review is needed before production.

## What it does

- Answer with verified citations, or say that it does not know.
- Keep every customer's data isolated, even if the language model is fully hijacked.
- Measure latency, tokens, cost, quality and blocked attacks for each request.
- Run on one laptop with Docker Compose, and describe the same system for AWS.

## Progress

| Phase | Status |
|---|---|
| 0. Repository, tooling and CI | Done |
| 1. API, database, identity and permissions | Done |
| 2. Data, ingestion and retrieval | Done |
| 3. Agents, jury, graph and human approval | Done, but never run with real Claude |
| 4. Telemetry, usage and dashboards | Done |
| 5. Attack, load and resilience suites | Done, except attacks on the real model |
| 6. Helm, Flux and admission policies | Done, in a local cluster. Signatures not tried yet |
| 7. Terraform and release pipeline | Written and checked without an account. Never run in AWS |
| 8. Documentation review and a run from a new clone | Done |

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

The answer appears at the address in `location`. Without a key, the API refuses questions with 503. This has not
run with a real key yet.

Read next: [architecture](docs/architecture.md) · [plan](docs/PLAN.md) · [deployment](deploy/README.md) · [decisions](docs/adr/README.md) · [threat model](docs/security/threat-model.md) ·
[running on AWS](docs/operations/aws.md) · [licenses](docs/licenses.md) · [contributing](CONTRIBUTING.md) · [security policy](SECURITY.md).
