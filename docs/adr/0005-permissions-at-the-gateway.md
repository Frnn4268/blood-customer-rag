# 5. Check permissions at the gateway and in the database

Status: accepted

## Context

A request passes through Envoy, the Blood API and PostgreSQL. If each one kept its own list of roles,
the lists would drift apart. Blood's cryptography is unaudited, so the API should not verify tokens.

## Decision

- **Envoy** verifies the token, removes identity headers sent by the client and writes its own.
- **OPA** decides whether a role may use a route. Envoy asks it before every request, and refuses the
  request if OPA does not answer.
- **PostgreSQL** decides which rows the caller sees.
- **The Blood API** holds no role policy. It passes the identity on and records each read.
- Roles and customer numbers are Keycloak attributes that only an administrator can change.

## Consequences

- The route policy lives in one file, `policies/gateway.rego`, with a test for every role and route.
- A mistake in OPA does not expose another customer's rows, and a mistake in PostgreSQL's policies
  does not open a route.
- Anyone who reaches the API without passing Envoy can claim any identity. Network isolation is
  therefore a security control, and it is tested.
