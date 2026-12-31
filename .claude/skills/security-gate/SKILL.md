---
name: security-gate
description: Review the security of a change before opening or merging a pull request. Use when a change touches authentication, permissions, SQL, prompts, agent tools, logging, containers, workflows or infrastructure.
---

# Security gate

Answer each question from the diff and name the test that proves it. "Not applicable" is a valid
answer; "probably fine" is not.

1. **Identity:** does the customer identity come only from the verified token, at every layer?
2. **Permission:** is access denied by default, and is there a test for a role that must be refused?
3. **Untrusted content:** can text from a user, document or tool result reach an instruction, a query,
   a file path, a URL or a log line unescaped?
4. **Separation of powers:** does any agent now combine untrusted content, private data and actions?
5. **Limits:** is every new loop, query, upload and model call bounded in size, time and cost?
6. **Exposure:** could a secret or personal data appear in a log, trace, error, prompt or cache key?
7. **Supply chain:** is every new dependency necessary, pinned and compatible with its use here?

Then run `make check`. Report findings by severity with file and line, the concrete attack, and the
fix. State what you could not verify.
