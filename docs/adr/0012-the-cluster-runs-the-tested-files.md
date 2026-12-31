# 12. The cluster runs the same files that the tests attack

Status: accepted

## Context

The rules at the gateway are the first line of defense, and more than a hundred tests attack them in Compose. The plan
was to write them again for Envoy Gateway, as Kubernetes resources. Two versions of the same rules drift apart, and
only one of them would be tested.

## Decision

- The chart contains links to the files that Compose uses: Envoy, OPA, PgBouncer, FalkorDB, the first setup of the
  database and its migrations. Helm copies their content into the package.
- What depends on the environment is changed while rendering: the sign-in server, the database, the number of proxies
  in front, and the collector. If a text to change is missing, rendering fails.
- The gateway is a normal deployment. There is no Envoy Gateway.
- PgBouncer runs inside each pod of the API, so nothing travels unencrypted over the network.
- Secrets have to exist before the first install. Flux asks External Secrets for them, so the chart knows nothing
  about AWS.
- Kubernetes refuses images without a digest, and those that the chart does not use. Kyverno refuses ours without the
  signature of the release workflow.
- The API documentation is not published. It is for local use.

## Consequences

- A change to `envoy.yaml` changes local use, tests and cluster at once.
- **The limits are for each copy of the gateway.** With six copies, a person can send six times as much. The limits in
  PostgreSQL, such as questions and money, are for everyone together. A shared limit needs Valkey and a rate limit
  service, and is worth it when the difference matters.
- The first setup of the database cannot run twice. If the first install fails after it, delete the database and
  every role of `db/bootstrap.sh` before trying again.
- The graph has one copy. While it restarts, questions about products fail and the rest works.
