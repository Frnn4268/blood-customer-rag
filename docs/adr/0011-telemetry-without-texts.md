# 11. Telemetry is pushed, and holds no texts

Status: accepted

## Context

We want to follow one request through every service, see what it cost, and be told when something breaks. Traces
and logs are read by more people than the database, so they must not hold what customers write.

## Decision

- **Everything is pushed to one OpenTelemetry Collector.** No service opens a port to be asked for metrics, and
  Envoy's administration port stays closed.
- **The gateway starts every trace** and drops the trace headers of the client. The question stores the trace, so the
  agents continue it minutes later.
- **Blood writes the trace in its logs, but sends no spans.** Its exporter only allows encrypted connections to other
  hosts, and its TLS is not audited. The gateway already measures the time that the API takes.
- **Docker sends the output of the containers to the collector.** Nothing gets access to Docker or to its files.
- **No texts.** The agents report names of agents, models, tokens, cost and results. The tracing of the Anthropic SDK
  is off, because a variable can make it include every text, and because it sends our trace to Anthropic. PostgreSQL
  does not log the details of errors, which can repeat a row.
- Prometheus, Tempo and Loki keep the data, and Grafana shows it. Locally they keep it for 7 days, and Tempo for 14.

## Consequences

- The logs of the gateway do hold the address and the id of the person. They are personal data.
- The exact cost is in PostgreSQL. The metrics are for graphs and alerts, and lose what was not sent before a crash.
- Alerts are visible in Prometheus and Grafana. Where to send them is still to be decided.
- `make up` still works without all this. It costs about 500 MB of memory.
