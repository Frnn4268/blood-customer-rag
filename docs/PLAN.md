# Customer RAG platform: project plan

Status: **approved**. Progress is tracked through pull requests, one block of work at a time.

## 1. Goal and limits

A multi-agent RAG that answers customer-support and customer-data questions, with the
public API written in Blood, runnable on one laptop and described for AWS.

- Nothing is deployed to a real AWS account.
- The product calls the real Claude API. It contains no simulated model and no demo mode.
- The API key is supplied later by the owner. Until then the platform starts and question endpoints
  return 503. Everything else works.
- Automated tests replace Claude at the HTTP boundary, only inside `tests/`. That is standard
  practice: CI must be free, repeatable and able to simulate a compromised model.
- All code and documentation are in English. The assistant answers in the user's language.

### What "ready" means here

| Proven by this project | Not provable without real accounts |
|---|---|
| Every test suite in section 8 passes locally and in CI definitions | Answer quality and judge accuracy with a real model |
| Attack containment when the model is fully hijacked | How often a real model falls for an injection |
| The Helm chart runs in a disposable local Kubernetes cluster | AWS quotas, IAM edge cases, first `apply` |
| Terraform validates, passes policy scans and mocked tests | Real cost, until `make verify-live` runs with a key |

## 2. Architecture

```mermaid
flowchart LR
  U[Client] -->|HTTPS + JWT| E[Envoy gateway]
  E --> B[Blood API]
  E --> O[OPA policies]
  A[Agent service - LangGraph]
  B --> P[(PostgreSQL + pgvector)]
  A -->|takes questions| P
  A --> G[(FalkorDB graph)]
  A -->|HTTPS| X[Egress proxy] --> L[Claude API]
  S[AWS Secrets Manager] -. API key .-> A
  K[Keycloak] -. signing keys .-> E
  B & A & E -. OpenTelemetry .-> C[Collector] --> M[Prometheus, Tempo, Loki, Grafana]
  P -. read-only views .-> R[Metabase]
```

| Component | Owns | Reason |
|---|---|---|
| Envoy | TLS, JWT signature checks, asking OPA, rate and size limits | Audited code does the cryptography that Blood's unaudited libraries should not |
| Blood API | Public REST API, OpenAPI/Swagger, permissions, customer queries, usage API, audit | The backend language chosen for the project |
| Agent service | LangGraph orchestration, retrieval, model calls | LangGraph does not exist for Blood |
| OPA | One permission policy, asked by Envoy | One source of truth, testable on its own |
| Egress proxy | The agents' only way out, to Anthropic alone | A hijacked agent service cannot send data elsewhere |
| PostgreSQL | Documents, vectors, customers, orders, waiting questions, usage ledger, audit | One durable store with row-level security |
| FalkorDB | Which products are bought by the same customers, without customer data | RDS does not list Apache AGE |

Blood talks to PostgreSQL through a local PgBouncer that handles TLS to the database. Blood and the agents
share no connection: see [ADR 0008](adr/0008-questions-wait-in-postgresql.md).

### Decisions that differ from earlier ideas

- **No Graphiti.** It needs an LLM to extract every fact, so it could not be tested here. The
  graph is built from purchase data and holds no customers: see
  [ADR 0010](adr/0010-product-graph-without-customers.md).
- **No separate memory store.** The agents read the last three questions of the same person about the same
  customer from PostgreSQL, where row-level security applies. After 30 minutes a conversation is over.
- **No Redis or Valkey.** Limits on questions and money are in PostgreSQL. Only the limits of requests would gain from
  it, once several gateways run.
- **No semantic cache by default.** Published attacks poison similarity-based caches and leak
  answers across users.
- **No code obfuscation.** See section 6.
- **No Langfuse.** Its documented minimums exceed this machine. Grafana shows the traces of the agents.

## 3. Agents

The graph and the reasons for it are in [ADR 0007](adr/0007-agents-without-tools.md).

- **Patterns:** routing, corrective retrieval, evaluator-optimizer, jury, human approval. The router also
  plans, so there is no separate planner.
- **No tools:** models return data, and our code does the reading with fixed queries.
- **Loop limits:** iterations, tokens, cost, wall time, and stop when a round adds no evidence.
- **Retrieval:** one vector per section, built from its title and text. Word search, rank fusion and a
  reranker were measured and left out: see [ADR 0006](adr/0006-search-by-meaning.md).
- **Jury:** faithfulness, usefulness and safety judges. Research shows judges share mistakes, so
  the evaluation suite compares the jury with one judge, and configuration keeps the winner.
- **Hallucinations:** abstain without evidence, verify that each citation exists, flag
  unsupported spans, then judge.

### Claude integration

- Official `anthropic` SDK inside LangGraph nodes, because framework wrappers can lag behind new
  model versions.
- Proposed models, all configurable: Claude Opus 5.6 for planning and writing, Claude Sonnet 5.6
  for judging, Claude Haiku 5.5 for routing. Opus 5.6 requires 30-day data retention.
- The writer uses native citations. Judges and router use structured outputs in separate calls,
  because the API does not allow both in one request.
- Typed error handling, and explicit handling of refusals and schema failures. Prompt caching is off,
  because it starts at 512 tokens and the instructions are shorter.
- The usage ledger stores input, output, cache-read and cache-write tokens from every response.

### Credentials

| Environment | Source of the key |
|---|---|
| Local | Docker secret file, ignored by Git |
| AWS | Secrets Manager, encrypted with KMS, read through Pod Identity and External Secrets |

Terraform creates the empty secret and its access policy; the value never enters Terraform state,
Git, images, logs or CI. Only the agent service can read it. A rotation runbook is included.
Keyless workload identity federation with Anthropic is documented as the next step.

### Separation of powers

No agent may combine untrusted content, private data and actions without human approval.

| Agent | Untrusted content | Private data | Actions |
|---|---|---|---|
| Router | the question | no | no |
| Grader | the question and policies | the caller's own orders, for questions about both | no |
| Writer and judges | the question and policies | the caller's own orders | no |

The only action is a request that a person decides: see [ADR 0009](adr/0009-a-person-decides.md).

The customer identity always comes from the verified token, never from model output. Agents call
fixed, parameterized queries and never write SQL.

## 4. Access control

Deny by default, enforced independently at two layers: OPA decides whether a role may use a route, and
PostgreSQL decides which rows each caller sees. Agents have no tools that could need a list. See
[ADR 0005](adr/0005-permissions-at-the-gateway.md).

| Permission | customer | support | analyst | kb_editor | auditor | admin |
|---|---|---|---|---|---|---|
| Ask questions | own data | assigned customers | - | - | - | - |
| Read customer records | own | assigned | masked | - | - | - |
| Approve requests to cancel or return | - | assigned customers | - | - | - | - |
| Manage documents | - | - | - | yes | - | - |
| Read usage and cost | - | - | yes | - | yes | yes |
| Read audit log | - | - | - | - | yes | - |
| Manage roles and limits | - | - | - | - | - | yes |

Admins do not get customer data implicitly. Two rows are not routes of the API: documents are loaded with a command, and
roles and limits are changed in the sign-in server and the settings. The role `kb_editor` exists, and can do nothing yet.

## 5. Observability

- One trace ID across Envoy, Blood, agents, database and model calls: see
  [ADR 0011](adr/0011-telemetry-without-texts.md) and [how to use it](operations/observability.md).
- **Request log:** route, role, latency, status, agents used, tokens, cost, document IDs, verdict.
- **Privacy:** prompts are not logged by default; personal data is masked before export.
- **Audit log:** append-only and separate from application logs.
- **Grafana:** latency p50/p95/p99, errors, saturation, tokens, spend rate, abstentions, blocked
  attacks, loop counts, jury disagreement. **Metabase:** cost by customer, agent, model and day.
- Alerts with a linked runbook for each one.

## 6. Security

| Threat | OWASP | MITRE ATLAS | Main controls | Proof |
|---|---|---|---|---|
| Direct and indirect prompt injection | LLM01, ASI01 | AML.T0051 | Separation of powers, content marked as data | Hijacked-model suite |
| Data leakage | LLM02 | AML.T0057, AML.T0086 | Token-bound identity, row security, output guard | Cross-customer suite |
| Excessive agency, tool misuse | LLM03, ASI02, ASI03 | AML.T0053 | Tool allow-lists, human approval | Forbidden-tool matrix |
| Supply chain | LLM04, ASI04 | AML.T0010 | Pinned digests, SBOM, signatures, admission policy | CI gates |
| Poisoned documents and memory | LLM05, LLM09, ASI06 | AML.T0070, AML.T0080 | Provenance, review state, quarantine, expiry | Poisoned-corpus suite |
| Cost and denial of service | LLM06 | AML.T0034, AML.T0029 | Budgets per user, loop limits, rate limits | Load and budget tests |
| Hallucination | LLM07 | - | Citations, abstention, jury | Golden set |
| System prompt extraction | LLM08 | AML.T0056 | No secrets in prompts, output guard | Extraction corpus |
| Unsafe output | LLM10, ASI05 | - | Typed output, escaping, no code execution | Schema fuzzing |
| Cascading failures | ASI07, ASI08 | - | Verified service identity, timeouts, circuit breakers | Fault injection |

The OWASP API Security Top 10 is mapped in the [threat model](security/threat-model.md), and ZAP scans the API from its OpenAPI file.

**Obfuscation:** rejected. It makes review and maintenance harder, and does not reliably stop AI
analysis. This is a public repository, so security never depends on the code staying hidden: it
depends on secrets staying out of Git, least-privilege access and tested controls.

**Residual risk:** Blood is pre-alpha, with known ownership-checker gaps and unaudited cryptography.
It stays behind Envoy, unprivileged, with no internet egress and no provider keys.

## 7. Infrastructure

- **Dockerfiles:** multi-stage, bases pinned by digest, minimal hardened runtime, non-root, no
  shell, build secrets never in layers, SBOM and provenance.
- **Compose:** `compose.yaml` runs the product, `compose.observability.yaml` adds telemetry, and
  `compose.reports.yaml` adds Metabase. Read-only filesystems, dropped capabilities, isolated networks, memory limits, health checks, file secrets.
- **Helm:** the same configuration files as Compose, autoscaling, disruption budgets, default-deny
  network policies, restricted pod security, schema-validated values. See
  [ADR 0012](adr/0012-the-cluster-runs-the-tested-files.md).
- **Terraform:** network, EKS with a private endpoint, RDS, ElastiCache, ECR, KMS, IAM through Pod
  Identity, load balancer with WAF, audit logging, backups; `dev`, `staging` and `prod`.
- **Flux:** pulls signed releases from the registry, so CI never holds cluster credentials. Kyverno
  rejects unsigned images. Terraform creates AWS resources; Flux owns everything in the cluster.
- **GitHub Actions:** actions pinned by commit, read-only tokens by default, AWS access only through
  OIDC, scanners isolated from secrets. Trivy must be newer than the March 2026 compromise
  (CVE-2026-33634) and checksum-verified. Deployment workflows ship disabled.

## 8. Test suites

A **test double for the Claude HTTP API** lives in `tests/` and is never packaged. It has a
*hijacked* mode that obeys every injected instruction and attempts every forbidden tool. This tests
that the architecture holds when the model has already lost.

`make verify-live` runs quality, judge, injection and cost checks against real Claude. It needs a
key, shows an estimated cost first, and is the final gate before production.

| Suite | Covers |
|---|---|
| Unit and property | Blood and Python domain logic, including generated inputs |
| Contract | API behavior fuzzed against OpenAPI |
| Permission matrix | Every role x route x owner combination, plus OPA policy tests |
| Row security | Cross-customer reads and writes attempted directly in SQL |
| Integration | Real PostgreSQL, Valkey, FalkorDB, Envoy and Keycloak |
| Agent | Routing, loop limits, repairs, abstention, human approval |
| Journey | A question and a cancellation through every container, with a stand-in for Claude |
| Attack | Hijacked model, injection corpus, poisoned documents, prompt extraction, garak |
| Retrieval | Recall@k, MRR and nDCG on a held-out set, with a regression threshold |
| Resilience | Slow or failing model, database, cache and graph |
| Load | k6 with latency and error thresholds |
| Dynamic security | ZAP baseline and API scan |
| Infrastructure | Lint, schema and policy checks, mocked Terraform tests, chart installed in kind |

## 9. Data

- **Online Retail II (UCI), CC BY 4.0:** customers, products and purchases.
- **Bitext customer support, CDLA-Sharing-1.0:** 24,635 different English questions, used only to
  measure search. Its answers are templates with blanks, so they are not indexed.
- **Synthetic policies:** written for a fictional store, in `data/policies`.
- Downloads are scripted and checksum-verified. Data is not committed.

## 10. Repository layout

```text
.claude/            project rules, skills, review agents, hooks
.github/workflows/  CI, security and release
api/                Blood API
agents/             Python package: ingestion, search and agents
policies/           OPA policies
db/                 migrations, roles, row security
data/               policies, evaluation questions and dataset licenses
deploy/             compose, chart, flux
infra/              Terraform module and environments
observability/      collector, dashboards, alerts
tests/              cross-service suites
docs/               architecture, decisions, threat model, runbooks
```

SOLID is applied where it helps: the team of agents receives the model, the search and the graph, and does not know how
they work. Test implementations live only in `tests/`. See [how the code is divided](architecture.md#how-the-code-is-divided).

`.claude/` contains `CLAUDE.md`, scoped rules, skills (`write-blood`, `security-gate`,
`update-threat-model`), a security reviewer and a Blood reviewer, plus hooks that
block secrets and unsafe commands.

## 11. Phases

Each phase ends with its tests passing and its documentation written.

| # | Phase | Done when |
|---|---|---|
| 0 | Repository, `.claude/`, tooling, CI skeleton | Lint and secret scan pass locally and in CI |
| 1 | Compose core, database, identity, Blood API, permissions | Permission matrix and row security pass |
| 2 | Data, ingestion, hybrid retrieval, retrieval evaluation | Retrieval thresholds recorded and met |
| 3 | Agents, loops, jury, graph, human approval | Agent suite passes; hijacked model is contained |
| 4 | Telemetry, usage ledger, dashboards, alerts | One request is traceable end to end |
| 5 | Attack, ZAP, load and resilience suites | No unresolved high-severity finding |
| 6 | Helm, Flux, Kyverno | Chart installs in a disposable kind cluster |
| 7 | Terraform and release pipeline | Validation, policy scans and mocked tests pass |
| 8 | Documentation review and clean-machine run | A new clone works by following the README |

## 12. Known constraints

- The Claude integration stays unverified against the real API until a key is available.
- 8 GB of RAM: Docker has 5 GB, so profiles run in turns and Kubernetes tests use a reduced set.
- Verified in phase 1: Keycloak uses about 540 MB, and Blood's driver works through PgBouncer.
- Limits at the gateway are for each copy of it. A shared limit needs Valkey, and is left for when it matters.
- To verify with the first release: that Flux and Kyverno accept signatures made with the current Cosign version.

## 13. Gaps found in the scope review

### Added to the scope

| Gap | Phase |
|---|---|
| Spike first: Blood HTTP server under concurrency, in a container, exporting telemetry | 1 |
| Exit plan: the OpenAPI contract and its tests let another language replace the Blood API | 1 |
| Personal data lifecycle: classification, masking before Claude, retention, deletion in every store | 1-3 |
| Safe ingestion: UTF-8 Markdown only, size and hidden-character checks, quarantine | 2 |
| User feedback, plus versioned prompts and models with rollback | 3 |
| Drift monitoring for quality, abstention and cost | 4 |
| Restore tests, recovery objectives and a disaster recovery runbook | 6-7 |
| AWS cost estimate per environment and budget alarms | 7 |
| License inventory, including FalkorDB (SSPL or AGPL) and dataset attribution | 7 |

### Needed from the owner before production

Anthropic key and spending limit, AWS account, domain and certificate, recovery objectives,
data retention periods, and an independent security review.

### Settled decisions

- No web interface. The product is the API and its Swagger documentation.
- The repository is public, which makes branch protection, CodeQL and secret scanning free.
- No paid service is used during development.

## 14. Main references

[OWASP LLM 2026](https://genai.owasp.org/resource/owasp-genai-llm-top-10-2026/) ·
[OWASP Agentic](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/) ·
[MITRE ATLAS 2026.07](https://atlas.mitre.org/atlas-data/dist/v6/ATLAS-2026.07.yaml) ·
[Adaptive attacks](https://arxiv.org/abs/2510.09023) ·
[Agents Rule of Two](https://ai.meta.com/blog/practical-ai-agent-security/) ·
[PoisonedRAG](https://arxiv.org/abs/2402.07867) ·
[Semantic cache attacks](https://arxiv.org/abs/2601.23088) ·
[Correlated judges](https://arxiv.org/abs/2605.29800) ·
[Contextual retrieval](https://www.anthropic.com/news/contextual-retrieval) ·
[Envoy Gateway JWT](https://gateway.envoyproxy.io/docs/tasks/security/jwt-authentication/) ·
[Flux verification](https://fluxcd.io/flux/components/source/ocirepositories/) ·
[Trivy advisory](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)
