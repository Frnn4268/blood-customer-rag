# Architecture decisions

| # | Decision | Status |
|---|---|---|
| [0001](0001-blood-api-python-agents.md) | Blood for the API, Python for the agents | Accepted |
| [0002](0002-audited-edge-for-cryptography.md) | Audited components do the public cryptography | Accepted |
| [0003](0003-real-claude-only.md) | The product calls only the real Claude API | Accepted |
| [0004](0004-worker-pool-for-blocking-routes.md) | The API keeps its network thread free with a worker pool | Accepted |
| [0005](0005-permissions-at-the-gateway.md) | Permissions are checked at the gateway and in the database | Accepted |
| [0006](0006-search-by-meaning.md) | Search uses one vector per section and nothing else | Accepted |
| [0007](0007-agents-without-tools.md) | A fixed team of agents without tools | Accepted |
| [0008](0008-questions-wait-in-postgresql.md) | Questions wait in PostgreSQL, and the agents open no port | Accepted |
| [0009](0009-a-person-decides.md) | Agents write requests down, and a person decides | Accepted |
| [0010](0010-product-graph-without-customers.md) | The graph holds products, not customers | Accepted |
| [0011](0011-telemetry-without-texts.md) | Telemetry is pushed, and holds no texts | Accepted |
| [0012](0012-the-cluster-runs-the-tested-files.md) | The cluster runs the same files that the tests attack | Accepted |
| [0013](0013-publishing-is-not-deploying.md) | Publishing is not deploying, and the state holds no secrets | Accepted |
| [0014](0014-two-people-publish-a-document.md) | Two people publish a document, and a service of its own stores it | Accepted |

A decision is never edited after it is accepted. A new one replaces it and links back.
