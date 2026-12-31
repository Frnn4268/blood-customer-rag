# 0001. Blood for the API, Python for the agents

Status: accepted, 2026-12-31

## Context

The project owner chose Blood for the backend. Agent orchestration needs LangGraph, which exists for
Python and JavaScript only. Before deciding, we verified with Blood 0.0.28 that it can run in a Linux
container, query pgvector through its PostgreSQL client, and exchange JSON over HTTP as a client.
Its HTTP server under load was not tested.

## Decision

- Blood owns the public API: routes, permissions, customer queries, usage and audit.
- A Python service owns orchestration, retrieval and calls to Claude. It is not reachable from outside.
- The OpenAPI contract and its tests do not depend on Blood.

## Consequences

- Two languages mean two toolchains and one internal network call.
- Claude's API key and outbound internet access stay out of the Blood process.
- If Blood fails the phase 1 load test, or its development stops, the API can be rewritten in another
  language against the same contract without touching the agents.
