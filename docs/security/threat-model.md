# Threat model

Baseline written before implementation. A control is **planned** until a test proves it, and the last
column names that test.

## What we protect

Customer records and orders, conversations, the document base, credentials, the audit log, and the
budget spent on model calls.

## Trust boundaries

```mermaid
flowchart LR
  subgraph Internet
    U[User]
  end
  subgraph Edge
    E[Envoy]
  end
  subgraph P["Private network"]
    B[Blood API]
    A[Agent service]
    D[(Data stores)]
  end
  C[Claude API]
  U -->|1 untrusted request| E
  E -->|2 verified identity| B
  B -->|3 question and who asked| D
  A -->|4 takes questions, scoped queries| D
  A -->|5 masked content| C
  C -->|6 untrusted output| A
```

Documents and model output are untrusted even though they arrive from inside the network.

## Threats

| ID | Threat (STRIDE) | Control | Status | Proof |
|---|---|---|---|---|
| T1 | Forged identity (S) | Signature check at Envoy; client identity headers removed | Active | `Edge` job |
| T2 | Direct call to Blood or the agents (S) | Isolated networks; the agents open no port | Active | `Edge` job |
| T3 | Reading another customer's data (I) | Identity from the token; row-level security | Active | `Database`, `API` and `Edge` jobs |
| T4 | Privilege escalation through roles (E) | Deny by default; roles only an administrator can change | Active | `Test` and `Edge` jobs |
| T5 | Prompt injection by users or documents (T, E) | Agents without tools; reading is done by fixed queries as the caller | Active | `Agents` job |
| T6 | Poisoned document or memory (T) | Provenance, review state, quarantine; conversations are never evidence, never shared and end after 30 minutes | Active | `Knowledge`, `Database` and `Agents` jobs |
| T7 | Data leaving through model output (I) | Output checks; no links, HTML or images; one outbound destination; no text in logs, traces or metrics | Active | `Agents`, `Edge` and `Telemetry` jobs |
| T8 | Unbounded cost or load (D) | Rate limits, budgets, loop limits | Active for each question, person and day | `Edge`, `API` and `Agents` jobs |
| T9 | Denied or altered actions (R) | Append-only audit log, written with each read | Active | `Database` and `API` jobs |
| T10 | Leaked credential (I) | History scan, push protection, Secrets Manager | Active for Git | `Secret scan` job |
| T11 | Compromised dependency or workflow (T) | Pinned commits and digests, 14-day cooldown, read-only tokens | Active for workflows | `Lint` job (zizmor) |
| T15 | One pod attacks the others in Kubernetes (E, I) | Nothing connects unless a rule names it; restricted pods without a Kubernetes token | Active | `Cluster` job |
| T16 | A foreign image runs in the cluster (T) | A list of images, each with a digest; ours need the signature of the release workflow | List and digest active, **signature not tried yet** | `Cluster` job |
| T12 | An agent changes an order (T, E) | Agents only write requests down; a person decides; PostgreSQL enforces it | Active | `Database`, `API`, `Agents` and `Edge` jobs |
| T13 | Learning what one customer bought from product advice (I) | The graph holds no customers; pairs need 20 buyers; read-only login | Active | `Agents` job |
| T14 | Reading customers through the reports (I) | A login that sees four views and no table; no texts or names in them; small groups left out | Active | `Database`, `API` and `Reports` jobs |

## Accepted risks

- **PostgreSQL trusts the service to say who is asking.** A fully compromised service could claim to
  be any customer. A model never chooses these values.
- **The agent service can read every question that is waiting.** It has to. Finished ones are visible only while
  it acts for the person who asked.
- **Anthropic receives questions, orders and policies.** Names inside a question are not masked, because no
  pattern finds them reliably. Opus 5.6 requires that Anthropic keeps the data for 30 days.
- **The audit log can be altered by a PostgreSQL superuser.** No service has that login. A copy
  outside the database is planned for phase 4.
- **Blood is pre-alpha.** Its ownership checker has known gaps. It runs without privileges, internet
  access or model credentials.
- **Unaudited password authentication** between Blood and its local PgBouncer. That network is not
  encrypted. From PgBouncer to PostgreSQL, TLS with a verified certificate is required.
- **The API trusts identity headers from its network.** It cannot check a signature itself, because
  Blood's cryptography is unaudited. Only the gateway shares that network.
- **Whoever can change this repository can change the bundled policies.** Pull requests are the review.
- **The check for suspicious wording is easy to avoid.** It only guides the reviewer of a document.
- **Rate limits count per gateway.** Six copies allow six times as much. Limits on questions and
  money are shared, because PostgreSQL counts them.
- **Names are a second way out of the cluster.** Code that runs in a pod can hide data in the names it looks up. The
  answer of a model alone cannot. A DNS firewall in Route 53 would close it.
- **A revoked token works until it expires,** which takes at most 5 minutes.
- **Prompt injection will sometimes succeed.** We rely on limiting its consequences.
- **One maintainer.** Reviews are not independent. An external review is required before production.
