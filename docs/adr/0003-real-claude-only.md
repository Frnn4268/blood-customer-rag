# 0003. The product calls only the real Claude API

Status: accepted, 2026-12-31

## Context

No Anthropic API key exists during development. A built-in simulated model would make demos easy, but
it could also be enabled by mistake and return invented answers to real users.

## Decision

- The product contains one kind of model adapter: the real Claude API.
- Without a key, the platform starts, reports that it is not ready, and question endpoints return 503.
- Tests replace Claude at the HTTP boundary, with code that lives only under `tests/`.
- `make verify-live` will check quality, injection resistance and cost once a key exists.

## Consequences

- Automated tests are free and repeatable, and can act out a fully hijacked model.
- Answer quality and real cost stay unproven until a key is supplied. Documentation must say so.
