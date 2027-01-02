# Running on AWS

> [!IMPORTANT]
> Nothing in this repository has been created in AWS. The files are checked without an account, so the first plan can
> still show something that AWS does not accept. **Creating this costs money from the first hour.**

## What it creates

```mermaid
flowchart TB
  I[Internet] --> W[WAF] --> B[Load balancer, TLS 1.3]
  subgraph vpc [Network with three zones]
    subgraph public [Public subnets]
      B
      N[NAT gateway]
    end
    subgraph nodes [Private subnets]
      K[EKS, private endpoint]
    end
    subgraph data [Subnets without exit]
      D[(PostgreSQL)]
    end
  end
  B --> K --> D
  K --> N --> A[Anthropic]
  K --> S[Secrets Manager]
  Y[KMS key] -.encrypts.-> D & S & K
```

| Topic | Decision |
|---|---|
| Access to the cluster | No public endpoint. Only the roles in `administrators`, never users or root |
| Rights of the pods | EKS Pod Identity. No access key exists |
| Machines | Bottlerocket, without shell. Pods cannot reach the rights of the machine |
| Passwords | Generated in memory and written to Secrets Manager. The state and the plans do not contain them |
| Database | TLS required, encrypted, no route to the internet |
| Logs | Network, cluster, database and firewall. One year in production, 30 days elsewhere |

`infra/service` is everything. `infra/environments` has one small file for each environment.

## Cost

List prices of `us-east-1` in USD for a month of 730 hours, read from the public price list on 2026-12-31. **Traffic, logs
and Anthropic are not included.**

| Part | dev | prod |
|---|---:|---:|
| EKS control plane | 73 | 73 |
| Machines: 2 × t4g.large, 3 × m7g.large | 98 | 179 |
| Disks of the machines | 11 | 16 |
| Disks of metrics, traces and logs: 3 × 10 GB | 2 | 2 |
| PostgreSQL: db.t4g.micro, db.m7g.large in two zones | 14 | 251 |
| NAT gateways: 1, 3 | 33 | 99 |
| Load balancer | 16 | 16 |
| Public IPv4 addresses: 4, 6 | 15 | 22 |
| Firewall, keys and secrets | 15 | 15 |
| **Total, about** | **277** | **673** |

The budget only sends a message. It stops nothing.

## Before the first time

1. An AWS account that has nothing else in it, with MFA for root and CloudTrail turned on for the whole organization.
2. A bucket for the state, with versions, encryption and no public access. Write its name in `infra/environments/*/main.tf`.
3. A DNS zone in Route 53, and an IAM role for administrators.
4. An OpenID Connect provider for sign-in. The Keycloak of this repository is for local use.
5. The role that Auto Scaling uses. A new account does not have it, and the key names it:
   `aws iam create-service-linked-role --aws-service-name autoscaling.amazonaws.com`.
6. A way into the network, such as AWS Client VPN or Systems Manager. The cluster cannot be reached without it.
7. A rule in GitHub that only you can create tags that start with `v`. Whoever creates one publishes signed images.

## First installation

The owner runs these. No workflow does, and Claude Code is blocked from doing it.

1. In `infra/environments/dev`, run `tofu init` and `tofu plan -out plan.tfplan`. Read the plan, then apply that file.
   If the first apply stops halfway, raise `passwords_version` by one before you repeat it. Otherwise the database and
   Secrets Manager can hold different passwords.
2. Write four secrets in Secrets Manager, as JSON. Terraform creates them empty.

   | Secret | Keys |
   |---|---|
   | `rag-dev/anthropic` | `anthropic_api_key` |
   | `rag-dev/gateway-tls` | `gateway.crt`, `gateway.key`. Only the load balancer sees it, so your own authority is enough |
   | `rag-dev/graph-tls` | `graph.crt`, `graph.key`, for the name `graph` |
   | `rag-dev/alerts` | `alert_webhook_url`, where [alerts](observability.md#alerts) go |

3. Copy `deploy/flux/clusters/example`, and fill in `cluster.yaml` with what `tofu output cluster_settings` prints.
4. Push a tag such as `v0.1.0`, so that the release workflow publishes signed images and chart. Write that version in
   `chart_version`. A new version runs only after a pull request changes it there.
5. Install Flux in the cluster for that folder.
6. Create the DNS record of the service for the load balancer.

Without `rag-dev/anthropic` everything starts, and questions are answered with 503.

## Changing passwords

All of them change together, without SQL by hand.

1. Set `passwords_version` of the module in `infra/environments/<name>/main.tf` one higher, and apply. Secrets Manager
   gets new values, and so does the administrator of the database.
2. Copy them into the cluster now, instead of within the hour:
   `kubectl -n customer-rag annotate externalsecret --all force-sync=$(date +%s) --overwrite`.
   Wait until `kubectl -n customer-rag get externalsecret` says `SecretSynced` for each.
3. Write the same number in `passwords_version` of `cluster.yaml`. Flux upgrades the chart, a job gives the logins their
   new passwords, and every service starts again with them.

From step 1 until the end of step 3 new connections can fail, so do it at a quiet time. If the job fails, the old
passwords stay, and the next upgrade tries again.

The key of Anthropic is simpler: write the new value, wait for External Secrets, restart `agents`, and revoke the old key.

## Restoring the database

PostgreSQL is the only store that has to be restored. The graph and the search index are built again from it and from the
public dataset.

1. Restore to a new instance, at a second before the damage. Never over the old one.
2. Compare the number of customers, orders and questions with what you expect.
3. Change `database_host` in `cluster.yaml`. Flux does the rest.
4. Delete again the customers who were [deleted](personal-data.md) after that second. The old instance lists them:

   ```sql
   SELECT substring(resource FROM '[0-9]+$')::bigint FROM audit.events
   WHERE action = 'customers.forget' AND occurred_at > '<that second>' ORDER BY id;
   ```

5. Keep the old instance until somebody has checked the service.

`tests/db/test_restore.py` rehearses these steps on every change with two local servers, except the one of Flux. It proves
that they bring back everything until that second. It does not say how long Amazon RDS takes.

| Goal | Value | Basis |
|---|---|---|
| Data lost at most | 5 minutes | How often RDS saves its log |
| Time to restore | Unknown | **Measure it in a rehearsal before production** |

## Removing an environment

Suspend Flux and delete the ingress first, or the load balancer stays and blocks the network. Production refuses to be
deleted until `production` is changed, which is on purpose.
