# 13. Publishing is not deploying, and the state holds no secrets

Status: accepted

## Context

The repository has to be ready for AWS without an account to try it. A workflow that can deploy needs rights in that
account, and whoever changes the workflow has them too. Terraform writes every value that it knows into its state.

## Decision

- The release workflow publishes images and a chart, and signs them as itself. It has no access to AWS, and no lasting
  key exists. An image with a serious problem that already has a solution is not signed.
- The cluster fetches what it runs. Flux accepts only a chart that this workflow signed, in the exact version that a
  pull request wrote into the settings of the cluster.
- Only the owner runs Terraform, and reads the plan first. No workflow plans or applies.
- Passwords are ephemeral values, which go to Secrets Manager and to PostgreSQL without passing through the state.
- Pods get their rights through EKS Pod Identity.
- One module describes everything, and each environment only names its sizes. We do not split it into more modules until
  two services share one.

## Consequences

- **Nobody has run this against AWS.** Mocked tests prove what we ask for. Limits, names that are taken and rights that
  are missing appear in the first plan or apply.
- Changing passwords has a manual step in PostgreSQL. See [Running on AWS](../operations/aws.md).
- Someone with only the state cannot read a password. Someone who may read Secrets Manager can.
- Images are built for ARM, like the machines of the cluster.
