---
paths:
  - "**/*.blood"
---

# Blood

- The toolchain is pinned to 0.0.28. Use the `write-blood` skill before writing code.
- Blood never terminates public TLS, verifies JWT signatures or holds provider keys. Envoy and the
  agent service do that with audited libraries.
- Declare effects in the signature (`needs`, `fails`). Only `main` provides host layers.
- Use `std.SecureMap` for keys that come from a request. `std.Map` has a predictable hash.
- Indexing traps and stops the program. On external input use `get_view` or `get`.
- SQL goes through `sql"..."` with bound values. Never use `sql.unsafe_raw` with request data.
- Bare `fn` is public. Mark helpers `priv`.
