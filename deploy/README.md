# Deployment

Nothing installs itself: **you decide when anything reaches AWS**, with [these steps](../docs/operations/aws.md). What has
been tried is in [project status](../docs/status.md).

| Folder | Content |
|---|---|
| `compose/` | Configuration shared by Compose and the chart |
| `chart/` | Helm chart of the whole service, without database and sign-in server |
| `flux/` | What a cluster runs, kept in step with this repository |

```mermaid
flowchart LR
  U[Client] --> L[Load balancer and WAF] --> G[Gateway]
  subgraph customer-rag namespace
    G --> O[OPA]
    G --> A[API and PgBouncer]
    W[Agents] --> F[(Graph)]
    W --> E[Exit proxy]
  end
  A --> D[(PostgreSQL)]
  W --> D
  E --> C[Anthropic]
```

## What the chart needs first

A namespace with these secrets. Each key becomes a file, and each service sees only its own.

| Secret | Keys |
|---|---|
| `gateway-tls` | `gateway.crt`, `gateway.key` |
| `graph-tls` | `graph.crt`, `graph.key`, for the name `graph` |
| `graph` | `graph_agents_password`, `graph_ingest_password` |
| `api` | `db_api_password` |
| `agents` | `db_agents_password`, `graph_agents_password` |
| `ingest` | `db_ingest_password`, `graph_ingest_password` |
| `migrate` | `db_migrator_password` |
| `bootstrap` | `postgres_admin_password` and the passwords of `migrator`, `api`, `agents`, `ingest` and `reports` as `db_*_password` |
| `grafana` | `grafana_admin_password`. Only with `telemetry.enabled` |
| `alerts` | `alert_webhook_url`. Optional: without it, alerts only show in Grafana |
| `anthropic` | `anthropic_api_key`. Optional: without it, the API refuses questions |

The values are in [chart/values.yaml](chart/values.yaml). A schema refuses unknown or missing ones.

## Order of an install

1. `bootstrap` creates the logins and the database. Only the first time.
2. `migrate` updates the tables, before the services change.
3. The services start.
4. `ingest` loads the policies.

## Test

`make test-chart` checks the rendered files. `make test-cluster` creates a cluster with [kind](https://kind.sigs.k8s.io),
installs the chart, checks permissions and network rules, and deletes the cluster. It needs about 2.5 GB of memory in
Docker.
