# 8. Questions wait in PostgreSQL

Status: accepted

## Context

An answer takes seconds to minutes. The first plan was that the Blood API would call an HTTP agent service and
stream the answer. Each open question would hold one of the API's few workers, a restart would lose it, and the
agent service would need its own port, its own token check and its own defenses.

Streaming also conflicts with the jury: text that is shown while it is written has not been judged.

## Decision

The API stores the question and answers 202. The agent service takes questions from the table, answers them, and
stores the result with its cost. The client reads the answer when it is ready.

```mermaid
sequenceDiagram
  participant C as Client
  participant B as Blood API
  participant P as PostgreSQL
  participant A as Agent service
  participant L as Claude
  A->>P: I can answer (every 10 s)
  C->>B: POST /v1/customers/{id}/questions
  B->>P: store, if this caller may see this customer
  B-->>C: 202 and where to read the answer
  A->>P: take the oldest question for 4 minutes
  A->>P: read policies and orders as the person who asked
  A->>L: write and judge
  A->>P: store answer, citations and cost
  C->>B: GET /v1/questions/{id}
  B-->>C: answered, abstained or failed
```

- **The agent service opens no port.** It reaches the database and, through a proxy, `api.anthropic.com`.
  That proxy cannot read the traffic, and it refuses every other destination.
- **PostgreSQL records who asked,** from the identity that the API sets for each transaction. Neither service
  can change it later.
- **No answer, no question.** The service reports for work only while it has a key that Anthropic accepts and
  the money for the day (5 US dollars by default) is not spent. Otherwise the API answers 503.
- **Limits for each person:** 3 open questions and 20 an hour.
- **Email addresses, phone numbers and card numbers** are masked before a question is sent to Claude.
- Questions are deleted after 90 days. Their cost stays, without a link to the person.

## Consequences

- The agents do not verify the token a second time, as the plan said. They have no way to receive one: nobody
  can call them. They trust what the API stored, which is the risk we had already accepted for the API.
- Clients have to ask again until the answer is ready.
- A crash costs time and not the question. After two failed attempts the question is marked as failed.
- Limits are counted in PostgreSQL, so this part does not need Valkey.
- Two services polling twice a second is a small, constant load on the database. Above a few hundred questions
  a minute, measure it again.
