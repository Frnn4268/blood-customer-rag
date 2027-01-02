# Observability

`make observe` starts the environment with its telemetry. Grafana is at <http://localhost:3000>. The user is `admin`,
and the password is in `.local/credentials/grafana_admin_password`.

```mermaid
flowchart LR
  E[Gateway] -->|traces, metrics| C[Collector]
  A[Agents] -->|traces, metrics| C
  D[Docker] -->|output of the containers| C
  C --> T[(Tempo)] & P[(Prometheus)] & L[(Loki)]
  T & P & L --> G[Grafana]
  P -->|alerts| M[Alertmanager] --> O[Your address]
```

## In the cluster

`telemetry.enabled` in the chart installs the same programs with the same files, and the example for Flux turns it on.
Two things differ:

- **Logs:** `deploy/flux/platform/node-logs.yaml` reads them from the disk of each machine. It has its own namespace,
  because the service itself may not look at a disk.
- **Grafana:** nothing outside the cluster reaches it. Run
  `kubectl -n customer-rag port-forward service/grafana 3000`. The password is in the secret `grafana`.

There is one copy of each. Prometheus, Tempo and Loki keep their data on a disk. To use your own collector, set
`telemetry.collector` instead.

## Follow one question

1. Take the `trace_id` from the audit log, `chat.questions`, or any line in Loki.
2. In Grafana, open **Explore**, choose **Traces** and paste it.
3. The trace shows the gateway, the decision of the policy service, the API, and each call to Claude with its model,
   tokens and cost.

## Metrics of the agents

| Metric | Labels | Meaning |
|---|---|---|
| `rag_taking_questions` | - | 1 while questions are answered |
| `rag_questions_total` | `state`, `reason` | Finished questions |
| `rag_question_wait_seconds` | - | From the question until an agent took it |
| `rag_question_duration_seconds` | `state` | From taking the question until its result |
| `rag_call_duration_seconds` | `agent`, `model`, `outcome` | Calls to Claude |
| `rag_tokens_total` | `model`, `kind` | Tokens |
| `rag_cost_total` | `model`, `agent` | US dollars |

`envoy_cluster_upstream_rq_total` counts each request twice, with and without its status code. Use
`envoy_cluster_upstream_rq_completed_total` instead.

## Cost and results over time

Prometheus forgets, and loses what was not sent before a crash. The exact numbers are in PostgreSQL:

- **API:** `GET /v1/reports/usage` has tokens and cost by day, agent and model for the last 30 days. Analysts, auditors
  and admins can read it.
- **Metabase:** `make reports` starts it at <http://localhost:3001> with one dashboard. The user is
  `admin@example.com`, and the password is in `.local/credentials/metabase_admin_password`.

Metabase keeps its accounts and dashboards in its own database, with the password of `reports` encrypted. Losing
`.local/credentials/metabase_key_password` means connecting it again.

Metabase signs in to PostgreSQL as `reports`. That login reads four views and no table, so nobody can use Metabase to
read a question, an answer or the name of a customer. It does show which customer numbers cost the most, so give
access to it only to people who may know that.

## Alerts

Alertmanager sends each alert as JSON to one address, and again after four hours. The address is a secret, because
whoever knows it can write there.

- **Locally:** put it in a file and run `ALERT_WEBHOOK_URL_FILE=<file> make observe`.
- **In the cluster:** the key `alert_webhook_url` in the secret `alerts`.

Without an address, alerts only show in Grafana. For email, Slack or a pager, change the receiver in
`observability/alertmanager.yaml`.

| Alert | First thing to look at |
|---|---|
| `QuestionsAreRefused` | The last line of the agents that says `changed` gives the reason: key, Claude or money |
| `ManyServerErrors` | **Answers of the API** and the logs of `api` and `db`. A missing key also causes 503 |
| `ManyFailedQuestions` | **Why a question had no answer**. The name of an agent means that its call to Claude failed |
| `ManyQuestionsWithoutAnswer` | The same panel. `not enough evidence` can mean that a policy is missing |
| `QuestionsWaitTooLong` | `PARALLEL_QUESTIONS`, or more copies of the agent service |
| `SpendingFast` | **Cost of each agent**. The service stops by itself at `DAILY_BUDGET_USD` |
| `NoTelemetryFromTheGateway` | The collector and the gateway |

`make test-alerts` checks that each one sounds when it should. The thresholds are guesses until there is real use.
