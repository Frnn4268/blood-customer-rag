# 9. Agents write requests down, and a person decides

Status: accepted

## Context

Customers ask support to cancel or return an order. An agent that could do that by itself would combine untrusted
text, private data and actions, which is the combination that prompt injection needs.

## Decision

The agents can only write down a request. A person in support reads the question and decides.

1. The router says whether the customer asks to cancel or return an order.
2. Code keeps only orders that the customer typed, owns and has not cancelled.
3. The request waits in `chat.requests`, next to the question it came from.
4. Someone in support who is assigned to that customer approves or rejects it. Nobody can decide a request that
   they made themselves, and a decision is final.
5. An approved cancellation cancels the order in the same transaction. An approved return only records the decision.

PostgreSQL enforces this, not only the API. The agents' login cannot decide or change an order. The API's login can
cancel an order only while an approved request for it exists, and it can never restore one.

## Consequences

- A hijacked model can at most add a request to the list, for an order that the customer named.
- The person who decides sees the customer's own words. The API does not show what a model thought.
- Someone in support can still approve a bad request. The audit log records who did.
- The answer to the customer never says that something was done. Their request appears in `GET /v1/requests`.
