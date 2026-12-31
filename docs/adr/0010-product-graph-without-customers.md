# 10. The graph holds products, not customers

Status: accepted

## Context

The plan was a graph of customers and products in FalkorDB, plus the memory of conversations. PostgreSQL keeps
customers apart with row-level security. FalkorDB has nothing like it: whoever may read a graph reads all of it.

## Decision

The graph holds products and one kind of edge: how many customers bought both. It holds no customer, order or date.

- An edge needs at least 20 customers, so that it describes a habit and not a person.
- Products are close when a large share of their buyers is the same, not when both are popular (cosine similarity).
  Each product keeps its 10 closest.
- `make data` rebuilds the graph from PostgreSQL and then swaps it in, so readers never see half of it.
- The agents' login can only run read-only queries on this graph. Our code writes the queries. A model only
  gives product names, and only their letters and digits reach the search.
- Anything that belongs to a person, such as the memory of a conversation, stays in PostgreSQL.

## Consequences

- There is no customer data to isolate, delete or leak in the graph.
- The number of buyers of a pair is visible to every customer. With 20 or more, we accept that.
- A question about what to buy fails while FalkorDB is down. All other questions still work.
- Only names that contain every word are found. "lamp red big" does not find "RED LAMP".
- FalkorDB uses the Server Side Public License. That matters to anyone who would offer it as a service.
