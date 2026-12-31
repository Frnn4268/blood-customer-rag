# Blood Customer RAG

A multi-agent retrieval platform that answers questions about customers, orders and support
policies. The public API is written in [Blood](https://github.com/anomalyco/blood), the agents run
on LangGraph, and answers come from Claude.

> **Status: under construction.** Nothing here has been deployed. Blood is pre-alpha and its
> cryptography is unaudited; the [plan](docs/PLAN.md) explains how the design contains that risk.

## What it will do

- Answer with verified citations, or say that it does not know.
- Keep every customer's data isolated, even if the language model is fully hijacked.
- Measure latency, tokens, cost, quality and blocked attacks for each request.
- Run on one laptop with Docker Compose, and describe the same system for AWS.

## Progress

| Phase | Status |
|---|---|
| 0. Repository, tooling and CI | Done |
| 1. API, database, identity and permissions | In progress |
| 2. Data, ingestion and retrieval | Planned |
| 3. Agents, jury, graph and human approval | Planned |
| 4. Telemetry, usage and dashboards | Planned |
| 5. Attack, load and resilience suites | Planned |
| 6. Helm, Flux and admission policies | Planned |
| 7. Terraform and release pipeline | Planned |
| 8. Documentation review | Planned |

## Run it locally

You need Docker with 5 GB of memory, [uv](https://docs.astral.sh/uv/) and OpenSSL.

```sh
make up
TOKEN=$(cd tests && uv run identity.py analyst)
curl --cacert .local/credentials/gateway.crt -H "Authorization: Bearer $TOKEN" \
  https://localhost:8443/v1/reports/sales-by-country
```

The API documentation is at <https://localhost:8443/docs/>. The answer above is an empty list, because loading the data arrives in phase 2. `make down` stops everything.
`make up` creates its own passwords and certificate in `.local/`. They are not secrets worth
protecting, and Git ignores them.

Read next: [plan](docs/PLAN.md) · [decisions](docs/adr/README.md) · [threat model](docs/security/threat-model.md) ·
[contributing](CONTRIBUTING.md) · [security policy](SECURITY.md).
