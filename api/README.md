# API

The public HTTP API, written in Blood 0.0.28. [openapi.yaml](openapi.yaml) is its contract, and the
tests check every answer against it.

| Endpoint | Who gets data |
|---|---|
| `GET /v1/customers/{id}` | The customer, or assigned support |
| `GET /v1/customers/{id}/orders` | The customer, or assigned support |
| `GET /v1/orders/{id}` | The customer, or assigned support |
| `POST /v1/customers/{id}/questions` | The customer, or assigned support |
| `GET /v1/questions/{id}` | The person who asked |
| `POST /v1/questions/{id}/feedback` | The person who asked |
| `GET /v1/requests` | The customer, or assigned support |
| `POST /v1/requests/{id}/decision` | Assigned support, but not the person who asked |
| `POST /v1/documents` | Editors |
| `GET /v1/documents` | Editors |
| `GET /v1/documents/{id}` | Editors |
| `POST /v1/documents/{id}/decision` | Editors, but not the one who sent it |
| `POST /v1/documents/{id}/withdrawal` | Editors |
| `GET /v1/reports/sales-by-country` | Analysts |
| `GET /v1/reports/usage` | Analysts, auditors and admins |
| `GET /v1/audit/events` | Auditors |
| `GET /health/live` | Anyone. The process is running. |
| `GET /health/ready` | Anyone. The database answers; 503 or 504 when it does not. |

## How a request is protected

1. Envoy verifies the token, asks OPA whether the role may use the route, and writes the caller's
   identity into `x-auth-*` headers. The API trusts those headers, so it must never be reachable
   without Envoy.
2. The API opens a transaction and tells PostgreSQL who is asking.
3. PostgreSQL returns only the rows that caller may see. See [db](../db/README.md).
4. The read is recorded in the audit log, in the same transaction. If that fails, no data is returned.

A record that does not exist and one the caller may not see get the same 404.

Errors use [problem details](https://www.rfc-editor.org/rfc/rfc9457). When every worker is busy the
API answers 503 with `Retry-After`; see [ADR 0004](../docs/adr/0004-worker-pool-for-blocking-routes.md).

## Questions

The API stores a question and answers 202. The [agent service](../agents/README.md) takes it from the
database and stores the answer; see [ADR 0008](../docs/adr/0008-questions-wait-in-postgresql.md). When no agent
service can answer, for example because there is no Anthropic key, the API refuses the question with 503.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `DB_HOST`, `DB_USER`, `DB_NAME` | required | Database connection |
| `DB_PASSWORD_FILE` | required | File that holds the password |
| `DB_PORT` | `5432` | Database port |
| `PORT` | `8080` | Port the API listens on |
| `WORKERS` | `8` | Concurrent requests that may use the database, up to 64 |

The connection to the database is not encrypted. It is meant for a PgBouncer in the same pod or
network, which handles TLS; that component is not built yet.

## Test

`make test-api` checks the code inside the pinned toolchain image, then tests the real API image
against PostgreSQL. Only Docker and [uv](https://docs.astral.sh/uv/) are needed.
