# Licenses of what we use

Read from the packages and repositories on 2026-12-31. This is an inventory, not legal advice.

> [!WARNING]
> **This repository has no license yet**, so others may read it but not reuse it. The owner chooses it.

| Part | License | What it means here |
|---|---|---|
| Envoy, OPA, Keycloak, Prometheus, OpenTelemetry Collector, Swagger UI, ZAP | Apache-2.0 | Free to use and distribute |
| PostgreSQL, pgvector, PgBouncer, dbmate | PostgreSQL, ISC and MIT | Free to use and distribute |
| **FalkorDB** | SSPL-1.0 or AGPL-3.0, your choice | Used without changes, only from the private network |
| Grafana, Loki, Tempo, k6 | AGPL-3.0 | Used without changes, as separate programs. Nothing of ours links to them |
| Metabase, open source edition | AGPL-3.0 | The same |
| Python packages, about 60 of 70 | MIT, BSD, Apache-2.0 | Free to use and distribute |
| `psycopg` | LGPL-3.0 | Installed as its own package, so it can be replaced |
| `certifi`, `tqdm`, `meteorjson` | MPL-2.0 in part | Applies to changes in their own files. We make none |
| bge-small-en-v1.5 | MIT | The model is inside the images `agents` and `ingest` |
| Online Retail II | CC BY 4.0 | Name the author: Chen, D. (2012) |
| Bitext customer support | CDLA-Sharing-1.0 | Only for tests, and in no image |

**Ask a lawyer before you sell this as a service:** the license of FalkorDB and the AGPL have conditions for programs
that others use over a network, above all if you change them.

Each published image carries the full list of its parts, which `docker buildx imagetools inspect` shows.
