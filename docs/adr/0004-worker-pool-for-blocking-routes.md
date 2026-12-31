# 0004. The API keeps its network thread free with a worker pool

Status: accepted, 2026-12-31

## Context

[ADR 0001](0001-blood-api-python-agents.md) made Blood conditional on a load test. Two properties of
its HTTP server shape the design:

- One thread handles every connection, so a slow query inside a handler would stall all users.
- A runtime trap, such as an index out of range, ends the whole process and not only the request.

We tested a prototype in a container limited to 2 CPUs and 256 MB, with PostgreSQL beside it. Client,
API and database shared one 8-core laptop, so these numbers compare scenarios. They are not a
capacity claim.

| Scenario (10 s each) | Answered | Refused with 503 | p50 | p95 |
|---|---|---|---|---|
| Health check, 50 clients | 166,249 | 0 | 2.2 ms | 6.8 ms |
| 20 ms query, 8 clients | 3,561 | 0 | 21.6 ms | 24.5 ms |
| 20 ms query, 40 clients | 3,716 | 0 | 102.9 ms | 119.7 ms |
| 20 ms query, 200 clients | 3,730 | 227,103 | - | - |
| Health check during the previous row | 1,721 | 0 | 4.8 ms | 11.3 ms |

Memory stayed under 6 MB. 17 malformed requests and 5,425 random mutations did not stop the process,
and shutting down under load dropped no request.

## Decision

- Blood stays as the API language.
- Routes that touch the database or another service run on a bounded worker pool. When it is full,
  the API answers 503 at once instead of queueing.
- Each request may hold a worker for 5 seconds at most, even if the database stops responding.
- Request data is read only with operations that return an error, never with ones that trap.

## Consequences

- The process needs a supervisor that restarts it, and at least two replicas in production.
- Fuzz tests run in CI, because one missed trap would affect every user.
- Handlers that call the agent service will need a longer limit and their own pool, so that slow
  answers cannot use up the workers that serve customer data.
