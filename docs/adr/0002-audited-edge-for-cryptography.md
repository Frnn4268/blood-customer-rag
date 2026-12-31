# 0002. Audited components do the public cryptography

Status: accepted, 2026-12-31

## Context

Blood's documentation states that its TLS, JWT and other cryptography are unaudited and not for
production. An API still needs TLS and signed tokens.

## Decision

- Envoy terminates TLS and verifies token signatures. Blood accepts traffic only from Envoy.
- The agent service verifies the user's token again with an established Python library.
- PgBouncer handles TLS to the database on behalf of Blood.

## Consequences

- Blood trusts claims that Envoy forwards, so network policy must make Envoy the only possible caller,
  and Envoy must remove any identity header sent by a client. Both need tests.
- Blood's PostgreSQL driver still uses its own unaudited code for password authentication. That traffic
  stays between Blood and its local PgBouncer. This risk is accepted and recorded in the threat model.
