# Security policy

This project is under construction and has never been deployed. Do not use it with real customer data.

## Report a vulnerability

Use [private vulnerability reporting](https://github.com/Frnn4268/blood-customer-rag/security/advisories/new).
Please do not open a public issue. Include the affected file or endpoint, the steps to reproduce it
and what an attacker would gain.

Only the latest commit on `main` receives fixes.

## Known risks

- Blood is pre-alpha. Its ownership checker has known gaps and its cryptography is unaudited.
  [ADR 0002](docs/adr/0002-audited-edge-for-cryptography.md) explains the containment.
- Prompt injection cannot be fully prevented. The design limits what a hijacked model can reach; see
  the [threat model](docs/security/threat-model.md).
