# API

The public HTTP API, written in Blood 0.0.28. Today it serves only its health endpoints.

| Endpoint | Meaning |
|---|---|
| `GET /health/live` | The process is running. Never touches the database. |
| `GET /health/ready` | The database answers. Returns 503 or 504 when it does not. |

Errors use [problem details](https://www.rfc-editor.org/rfc/rfc9457). When every worker is busy the
API answers 503 with `Retry-After`; see [ADR 0004](../docs/adr/0004-worker-pool-for-blocking-routes.md).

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
