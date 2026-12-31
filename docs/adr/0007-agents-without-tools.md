# 7. A fixed team of agents without tools

Status: accepted

## Context

An agent that chooses its own tools can be talked into choosing the wrong ones. Questions and documents are
written by other people, so we must assume that prompt injection will sometimes succeed.

## Decision

LangGraph runs a fixed graph. Models only return data: a route, searches, text with citations, or a verdict.
Our code does all reading, with fixed queries that run as the caller.

```mermaid
flowchart TD
  Q[Question] --> R[Router - Haiku 5.5]
  R -->|not about the shop| X[Abstain]
  R -->|orders or both| O[Read the caller's orders]
  R -->|policy| S[Search the policies]
  R -->|what to buy| P[Read the product graph]
  P --> W
  O -->|both| S
  O -->|orders| W
  S --> G{Grader - Haiku 5.5: enough?}
  G -->|no, at most 3 rounds| S
  G -->|no, nothing new| X
  G -->|yes| W[Writer with citations - Opus 5.6]
  W --> C{Checks without a model}
  C -->|broken, at most 2 repairs| W
  C -->|passed| J{3 judges - Sonnet 5.6}
  J -->|one rejects, at most 2 repairs| W
  J -->|still rejected| X
  J -->|all approve| A[Answer]
```

- **The router is also the planner.** It picks the sources and writes up to three searches. A separate
  planner would add a call to every question, and there are only three sources to plan for.
- **Checks come before judges.** Code verifies that each citation points to evidence we supplied, and refuses
  links, HTML, images and email addresses, which are ways to send data out.
- **All judges must agree.** With a majority, two judges could outvote the only one that saw the problem.
- **One question has a budget:** 16 calls, 0.50 US dollars and 150 seconds.
- **A failure is not an answer.** If Claude cannot be reached, the question fails with an error. "I don't
  know" is only for questions we could not answer from the evidence.

## Consequences

- A model that obeys an attacker can write a bad sentence, but cannot read another customer's data or send
  anything elsewhere. `tests/agents/test_injection.py` checks this with models that cooperate with the attacker.
- A new ability needs new code and a review, not only a new prompt.
- If Claude refuses to write an answer, Anthropic tries another model in the same request (a beta feature).
  The ledger records which model answered.
- Prompt caching is off. Claude caches from 512 tokens, and our instructions are shorter.
- Opus 5.6 requires that Anthropic keeps the data for 30 days.
- Real quality, cost and judge accuracy are unknown until this runs with a key.
