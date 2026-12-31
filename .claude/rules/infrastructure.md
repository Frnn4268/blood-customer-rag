---
paths:
  - "**/Dockerfile*"
  - "deploy/**"
  - "infra/**"
  - ".github/**"
---

# Infrastructure

- Pin images by digest and GitHub Actions by commit, with the version in a comment.
- Containers run as non-root with a read-only filesystem, no capabilities and explicit limits.
- Networks deny by default. State why each opened path exists.
- IAM policies name exact actions and resources. A wildcard needs a written justification.
- Secret values never appear in Terraform, Helm values, images or workflow logs.
- Deployment workflows stay disabled.
