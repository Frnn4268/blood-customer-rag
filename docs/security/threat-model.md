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
    I[Document service]
    D[(Data stores)]
  end
  C[Claude API]
  U -->|1 untrusted request| E
  E -->|2 verified identity| B
  B -->|3 question and who asked| D
  A -->|4 takes questions, scoped queries| D
  I -->|7 inspects and publishes| D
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
| T6 | Poisoned document or memory (T) | A text is fixed when it is sent, inspected without a model, and read by Claude only after a second editor approved it; one editor is enough to withdraw it; conversations are never evidence, never shared and end after 30 minutes | Active | `Knowledge`, `Database`, `API`, `Edge` and `Agents` jobs |
| T7 | Data leaving through model output (I) | Output checks; no links, HTML or images; one outbound destination; no text in logs, traces or metrics | Active | `Agents`, `Edge` and `Telemetry` jobs |
| T8 | Unbounded cost or load (D) | Rate limits, budgets, loop limits | Active for each question, person and day | `Edge`, `API` and `Agents` jobs |
| T9 | Denied or altered actions (R) | Append-only audit log, written with each read | Active | `Database` and `API` jobs |
| T10 | Leaked credential (I) | History scan, push protection, Secrets Manager | Active for Git. Passwords never reach the state of Terraform | `Secret scan` and `Infrastructure` jobs |
| T11 | Compromised dependency or workflow (T) | Pinned commits and digests, 14-day cooldown, read-only tokens | Active for workflows | `Lint` job (zizmor) |
| T17 | Somebody takes over the AWS account through this repository (E) | No workflow has rights in AWS; no lasting keys; private cluster endpoint | Written, **never run in AWS** | `Infrastructure` job |
| T15 | One pod attacks the others in Kubernetes (E, I) | Nothing connects unless a rule names it; restricted pods without a Kubernetes token | Active | `Cluster` job |
| T16 | A foreign image runs in the cluster (T) | A list of images, each with a digest; ours need the signature of the release workflow | List and digest active, **signature not tried yet** | `Cluster` job |
| T12 | An agent changes an order (T, E) | Agents only write requests down; a person decides; PostgreSQL enforces it | Active | `Database`, `API`, `Agents` and `Edge` jobs |
| T13 | Learning what one customer bought from product advice (I) | The graph holds no customers; pairs need 20 buyers; read-only login | Active | `Agents` job |
| T14 | Reading customers through the reports (I) | A login that sees four views and no table; no texts or names in them; small groups left out | Active | `Database`, `API` and `Reports` jobs |

Threats to the language model are mapped to the OWASP lists and MITRE ATLAS in the [plan](../PLAN.md#6-security).

## OWASP API Security Top 10 (2023)

| Risk | What stops it | Tests |
|---|---|---|
| API1 Broken object level authorization | Row security in PostgreSQL, with the customer of the token. Others answer 404 | `test_matrix`, `test_only_the_person_who_asked_reads_the_answer` |
| API2 Broken authentication | Signature, issuer, audience and expiry checked at the gateway | `test_altered_or_unsigned_tokens_are_refused`, `tests/edge/test_sign_in.py` |
| API3 Broken object property level authorization | Every answer is built field by field, and unknown fields are refused | Contract tests in `tests/api` |
| API4 Unrestricted resource consumption | Limits of size, time and requests, and of questions and money for each person | `test_one_user_cannot_use_up_the_limit_of_another`, `test_steady_load` |
| API5 Broken function level authorization | OPA refuses what no rule allows | `test_matrix`, `test_unknown_routes_are_refused_with_a_valid_token` |
| API6 Sensitive business flows | A person approves every change of an order, and a second editor every document | `test_only_support_cancels_an_order_and_only_through_a_request`, `test_a_document_needs_two_editors_and_can_be_withdrawn` |
| API7 Server side request forgery | The API takes no addresses and has no internet | `test_the_agents_can_only_reach_anthropic` |
| API8 Security misconfiguration | Security headers, TLS 1.2 or newer, containers without privileges | `test_zap_finds_nothing`, `test_security_headers_are_on_every_answer` |
| API9 Improper inventory management | One contract, compared with what the API answers. Other routes do not exist | Contract tests, `test_internal_services_are_not_published` |
| API10 Unsafe consumption of APIs | What Claude answers is untrusted, and is checked before it is stored | `tests/agents/test_injection.py` |

## Accepted risks

- **PostgreSQL trusts the service to say who is asking.** A fully compromised service could claim to
  be any customer. A model never chooses these values.
- **The agent service can read every question that is waiting.** It has to. Finished ones are visible only while
  it acts for the person who asked.
- **Anthropic receives questions, orders and policies.** Names inside a question are not masked, because no
  pattern finds them reliably. Opus 5.6 requires that Anthropic keeps the data for 30 days.
- **The audit log can be altered by a PostgreSQL superuser.** No service has that login. There is no
  copy outside the database.
- **Blood is pre-alpha.** Its ownership checker has known gaps. It runs without privileges, internet
  access or model credentials.
- **Unaudited password authentication** between Blood and its local PgBouncer. That network is not
  encrypted. From PgBouncer to PostgreSQL, TLS with a verified certificate is required.
- **The API trusts identity headers from its network.** It cannot check a signature itself, because
  Blood's cryptography is unaudited. Only the gateway shares that network.
- **Whoever can change this repository can change the bundled policies.** Pull requests are the review.
- **The check for suspicious wording is easy to avoid.** It only guides the reviewer of a document.
- **Two editors who agree can publish anything.** So can one person with two accounts of that role. The audit log shows
  who sent and who approved. Claude still has no tools, so a bad text can only make answers worse.
- **The document service could store other text than what was approved,** if somebody took it over. PostgreSQL compares
  the fingerprint that it reports, not the sections. It has no way in and no internet.
- **Rate limits count per gateway.** Six copies allow six times as much. Limits on questions and
  money are shared, because PostgreSQL counts them.
- **Names are a second way out of the cluster.** Code that runs in a pod can hide data in the names it looks up. The
  answer of a model alone cannot. A DNS firewall in Route 53 would close it.
- **A new pod starts without network rules.** They arrive after about half a second in the local cluster, and Amazon EKS
  works in the same way. Only our own signed images start there, and nobody can send them anything that early. The
  strict mode of EKS would close it, and needs rules for the system pods too.
- **A revoked token works until it expires,** which takes at most 5 minutes.
- **Prompt injection will sometimes succeed.** We rely on limiting its consequences.
- **One maintainer.** Reviews are not independent. An external review is required before production.
