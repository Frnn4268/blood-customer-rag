# Project status

Last reviewed on 2027-01-02. The code is complete for local use. It has never answered with real Claude, and has never
been created in AWS. **Do not use it with real customers until the table below is done.**

## What you have to provide

| What is missing | What you provide | Where it goes | How you know that it works |
|---|---|---|---|
| Answers from real Claude | An Anthropic API key, with a spending limit in its console | Locally, the file `secrets/anthropic_api_key`, then `make up`. In AWS, the secret `rag-<environment>/anthropic` | `make verify-live`. It costs about 2 US dollars (an estimate) and asks first |
| AWS | An account, a bucket for the state, a DNS zone and a role for administrators | The bucket and the name of the service in `infra/environments/*/main.tf`. The rest in a `terraform.tfvars` next to it, which Git ignores | `tofu plan`, then the steps of [running on AWS](operations/aws.md) |
| Sign-in for production | An OpenID Connect provider. See what its tokens need below | `identity_issuer` and `identity_jwks_uri` in the `cluster.yaml` of your cluster | A person signs in and reads only their own data |
| Signed images | A tag such as `v0.1.0`, after you protect `v*` tags in GitHub | GitHub, then `chart_version` in `cluster.yaml` | Flux installs the chart, and Kyverno accepts its images |
| Time to restore the database in AWS | A rehearsal there | [Restoring the database](operations/aws.md#restoring-the-database) | You know the time, and it is short enough |
| Alerts that reach somebody | An address that accepts JSON, such as the one of a pager | Locally, a file named by `ALERT_WEBHOOK_URL_FILE`. In AWS, the secret `rag-<environment>/alerts` | You get a message. See [alerts](operations/observability.md#alerts) |
| Periods for personal data | A decision, with legal advice | [Personal data](operations/personal-data.md) | The periods there are yours |
| License of this repository | A decision | A `LICENSE` file | Others know if they may reuse it |
| Independent security review | Somebody who did not write this | - | Their findings are closed |

### What the tokens of your sign-in provider need

| Claim | Value |
|---|---|
| `iss` | The same text as `identity_issuer` |
| `aud` | `rag-api` |
| `exp` | Required. Keep it short, because a revoked token works until then |
| `app_role` | `customer`, `support`, `analyst`, `kb_editor`, `auditor` or `admin` |
| `customer_id` | For customers, their number as text. People must not be able to change this or their role |

## What is proven

`make check` and CI run all of this on every change.

| Topic | How |
|---|---|
| Who can read what | Every role against every route, and attacks directly in SQL |
| New documents | Two editors, the real inspection and a search that finds the text, through every layer |
| A hijacked model | A stand-in for Claude that obeys the attacker, only in `tests/` |
| Attacks on the API | OWASP ZAP as two roles, forged tokens, requests made up from the contract |
| Restoring the database | Back to the second before the damage, on a second local server |
| Broken parts | Each one is stopped while somebody asks |
| Load | 50 reads a second for 30 seconds, on a laptop and in CI |
| Kubernetes | The chart is installed and upgraded in a disposable cluster with one machine |
| AWS | Types, unsafe settings, and tests with made-up answers. **No account was used** |

## What only fits local use

| Part | Today | For production |
|---|---|---|
| Keycloak | Production mode with its own database, but without TLS and only on this machine | Your own provider, or this one behind a proxy with a certificate. The chart does not include one |
| Metabase | Its own database, one administrator, only on this machine | Accounts for its readers and a way in with TLS. The chart does not include Metabase |
| Product graph | One copy. While it restarts, questions about what to buy fail | Enough for most uses, because it is built again from PostgreSQL |
| Limits at the gateway | Each copy counts on its own | A shared counter, once several copies make a difference. Limits on questions and money are shared already |

Blood is pre-alpha and its cryptography is unaudited.
[ADR 0002](adr/0002-audited-edge-for-cryptography.md) explains how the design contains that.
