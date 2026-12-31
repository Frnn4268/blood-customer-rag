# Contributing

## Set up

You need Git, Docker, Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and
[pre-commit](https://pre-commit.com).

```sh
make setup   # install the Git hooks
make check   # run everything CI runs
```

## Make a change

1. Create a branch from `main`, for example `phase-1/permissions`.
2. Keep each commit to one idea, with a message that explains why.
3. Include the tests and documentation in the same pull request.
4. Open a pull request. All checks must pass and every review thread must be resolved.

Record a decision in [docs/adr](docs/adr) when it is hard to reverse or would surprise a new reader.
Update the [threat model](docs/security/threat-model.md) when a change adds an entry point, a data
store, an agent tool or a trust boundary.

## AI assistance

This project is built with Claude Code, and its commits say so. Project rules, skills and reviewers
are in [.claude](.claude/CLAUDE.md). Whoever merges a change is responsible for it.
