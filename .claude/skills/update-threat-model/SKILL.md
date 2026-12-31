---
name: update-threat-model
description: Keep docs/security/threat-model.md accurate. Use when a change adds an entry point, data store, agent, tool, external service or trust boundary, or when a planned control becomes tested.
---

# Update the threat model

1. Read `docs/security/threat-model.md` and the diff.
2. Update the diagram if data crosses a boundary in a new way.
3. Add new threats with the next free ID. Never reuse or renumber an ID.
4. Change a control to **Active** only when a test in this repository proves it, and name that test.
5. Record any risk that is knowingly left open under "Accepted risks", with its containment.
6. Check that the OWASP and MITRE ATLAS mapping in `docs/PLAN.md` still matches.
