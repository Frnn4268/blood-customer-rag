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

Read next: [plan](docs/PLAN.md) · [decisions](docs/adr/README.md) · [threat model](docs/security/threat-model.md) ·
[contributing](CONTRIBUTING.md) · [security policy](SECURITY.md).
