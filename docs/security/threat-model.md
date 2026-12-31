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
  B -->|3 question + user token| A
  A -->|4 scoped queries| D
  A -->|5 masked content| C
  C -->|6 untrusted output| A
```

Documents and model output are untrusted even though they arrive from inside the network.

## Threats

| ID | Threat (STRIDE) | Control | Status | Proof |
|---|---|---|---|---|
| T1 | Forged identity (S) | Signature check at Envoy; client identity headers removed | Active | `Edge` job |
| T2 | Direct call to Blood or the agents (S) | Isolated networks; token verified again by the agents | Networks active; agents planned, phase 3 | `Edge` job |
| T3 | Reading another customer's data (I) | Identity from the token; row-level security | Active | `Database`, `API` and `Edge` jobs |
| T4 | Privilege escalation through roles (E) | Deny by default; roles only an administrator can change | Active | `Test` and `Edge` jobs |
| T5 | Prompt injection by users or documents (T, E) | Agents without tools; reading is done by fixed queries as the caller | Active in the package; service planned, phase 3 | `Agents` job |
| T6 | Poisoned document or memory (T) | Provenance, review state, quarantine, expiry | Active for documents; memory planned, phase 3 | `Knowledge` and `Database` jobs |
| T7 | Data leaving through model output (I) | Output checks; no links, HTML or images; masked logs | Output checks active; masked logs planned, phase 4 | `Agents` job |
| T8 | Unbounded cost or load (D) | Rate limits, budgets, loop limits | Active for each question; budgets per user planned, phase 3 | `Edge` and `Agents` jobs |
| T9 | Denied or altered actions (R) | Append-only audit log, written with each read | Active | `Database` and `API` jobs |
| T10 | Leaked credential (I) | History scan, push protection, Secrets Manager | Active for Git | `Secret scan` job |
| T11 | Compromised dependency or workflow (T) | Pinned commits and digests, 14-day cooldown, read-only tokens | Active for workflows | `Lint` job (zizmor) |

## Accepted risks

- **PostgreSQL trusts the service to say who is asking.** A fully compromised service could claim to
  be any customer. Services verify the token themselves, and a model never chooses these values.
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
- **Rate limits count per gateway.** Two gateways allow twice as much. Phase 6 needs a shared count.
- **A revoked token works until it expires,** which takes at most 5 minutes.
- **Prompt injection will sometimes succeed.** We rely on limiting its consequences.
- **One maintainer.** Reviews are not independent. An external review is required before production.
