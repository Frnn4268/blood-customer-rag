# Project instructions

Multi-agent customer RAG. Public API in Blood, agents in Python with LangGraph, answers from Claude.
Architecture, permissions and phases: `docs/PLAN.md`. Read the section you are about to change.

## Commands

- `make check`: everything CI runs. Run it before every push.
- `make test`: tests only.

## Always

- Write code, comments, commits and documentation in English.
- Work on a branch and open one pull request per block of work. CI must pass before merging.
- Finish each change with its tests and documentation in the same pull request.
- Report what was not tested. Never describe a check as passing unless it ran.

## Never

- Deploy. Nothing here touches a real AWS account or a cluster other than a local kind cluster.
- Read, print or commit secrets. `secrets/` and `.env` belong to the owner.
- Put a simulated model in the product. Test doubles for Claude live only under `tests/`.
- Take a customer identity from model output, request body or headers. It comes from the verified token.
- Give one agent untrusted content, private data and actions together without human approval.
- Let a model write SQL, shell commands or code that runs.
