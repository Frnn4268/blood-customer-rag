---
paths:
  - "**/*.py"
---

# Python

- Full type hints. Validate external input at the boundary, then pass typed objects inward.
- Domain code does not import frameworks, database drivers or the Anthropic SDK. Adapters do.
- Call Claude with the official `anthropic` SDK. Check `stop_reason` before reading content and
  record `usage` for every response, including failed attempts that report it.
- Every loop that calls a model has limits for iterations, tokens and time.
- Every network call has a timeout.
