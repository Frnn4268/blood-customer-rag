# Architecture

How the service works today. The [plan](PLAN.md) says why it was scoped this way, and the [decisions](adr/README.md) what
else was considered.

## Parts

```mermaid
flowchart LR
  U[Client] -->|HTTPS and token| E[Envoy]
  K[Sign-in server] -. keys .-> E
  E -->|may this role?| O[OPA]
  E --> B[Blood API]
  B -->|PgBouncer| P[(PostgreSQL)]
  A[Agents] --> P
  D[Documents] --> P
  A --> G[(FalkorDB)]
  A --> X[Exit proxy] --> C[Claude]
  B & A & E -.-> T[Telemetry]
  P -. four views .-> M[Metabase]
```

| Part | Its only job | Folder |
|---|---|---|
| Envoy | Checks tokens, sizes and limits. The only way in | `deploy/compose/envoy.yaml` |
| OPA | Says which role may use which route | `policies/` |
| Blood API | Reads and writes for the person in the token. Never calls a model | `api/` |
| Agents | Take questions, collect evidence, ask Claude, check the answer. They open no port | `agents/` |
| Documents | Inspects and publishes what editors send. Calls no model | `agents/src/rag/documents.py` |
| Exit proxy | Lets the agents reach `api.anthropic.com` and nothing else | `deploy/compose/egress.yaml` |
| PostgreSQL | Everything that has to last, and which rows each person sees | `db/` |
| FalkorDB | Which products are bought together. No customers | `agents/src/rag/graph.py` |
| Telemetry | One trace through all parts, without texts | `observability/` |

## A question, from start to end

```mermaid
sequenceDiagram
  actor P as Person
  participant E as Envoy and OPA
  participant B as Blood API
  participant D as PostgreSQL
  participant A as Agents
  participant C as Claude
  P->>E: question and token
  E->>E: signature, limits, role
  E->>B: who asks, from the token
  B->>D: store it, if this person may see this customer
  B-->>P: 202 and an address
  A->>D: take the question
  A->>C: Haiku: what is it about?
  A->>D: orders and policies, as the person who asked
  A->>C: Haiku: is this enough? Up to 3 rounds
  A->>C: Opus: write, with citations
  A->>A: citations exist, no links, no addresses
  A->>C: Sonnet, 3 judges: all have to agree
  A->>D: answer, citations, tokens and cost
  P->>E: read the answer
```

An answer that fails goes back to the writer at most twice. Then the result is "I don't know", with a reason. One question
costs at most 0.50 US dollars and 150 seconds.

## Who can read what

Two parts decide on their own, so a mistake in one is not enough.

```mermaid
flowchart LR
  T[Role in the token] --> O{OPA: may this role use this route?}
  O -->|no| R[403]
  O -->|yes| D{PostgreSQL: may this person see this row?}
  D -->|no| N[404]
  D -->|yes| A[Answer and a line in the audit log]
```

The agents act as the person who asked, so a model that follows an attacker sees no more than that person.

## Data

| Schema | Holds | Who writes |
|---|---|---|
| `app` | Customers, orders, products | Data loader |
| `kb` | Policies, their sections and vectors, and what editors sent | Data loader, API and documents |
| `chat` | Questions, answers, model calls, requests to change orders | API and agents |
| `audit` | Who read or decided what. Rows cannot be changed | API |
| `reporting` | Views with totals, without names or texts | Nobody |

[Personal data](operations/personal-data.md) says how long each part keeps it, and how to delete it.

## When a part is down

`tests/edge/test_resilience.py` and `tests/edge/test_attacks.py` try these.

| Down | What people see |
|---|---|
| PostgreSQL, PgBouncer or API | 503 or 504 within 11 seconds. It recovers alone |
| OPA | Everything is refused |
| Sign-in server | Nobody new can sign in. Tokens work until they expire, after 5 minutes |
| Agents, or no key of Anthropic | New questions get 503. Everything else works |
| FalkorDB | Questions about what to buy fail. Everything else works |
| Documents | What editors send waits. Withdrawing still works |

## How the code is divided

- **Agents:** `answering.py` decides the order of the steps, and receives Claude, the search and the graph as parameters.
  It only knows what it needs from them (`Finder` and `Related`), so tests replace them without a network.
- **API:** `routes.blood` knows HTTP, `store.blood` knows SQL and `work.blood` knows the rules.

## Where it runs

- **On a laptop:** Docker Compose, see the [README](../README.md).
- **In Kubernetes:** a Helm chart with the same configuration files, see [deployment](../deploy/README.md).
- **In AWS:** the same chart, with Terraform for the rest. See [running on AWS](operations/aws.md).
