---
name: write-blood
description: Write, change or debug Blood code in this repository. Use before touching any .blood file or package.blood, and when a Blood check, test or build fails.
---

# Write Blood

Blood is newer than most training data, so code written from memory tends to be Rust that does not
compile. Read the toolchain's own documentation first; it matches the pinned version exactly.

1. Confirm `blood --version` prints `0.0.28`.
2. Read `~/.blood/toolchains/v0.0.28/share/skill/SKILL.md`. When a check fails, look the code up in
   `references/errors.md` and `references/traps.md` in the same folder.
3. Before writing a helper, search for an existing one: `blood pkg search <word>` and
   `blood map --sig 'std.*<word>*'`.
4. Edit, then run `blood test`. Finish with `blood check` and `blood lint`.

## Facts this project already verified

- An HTTPS client needs an explicit TLS layer. The README example fails with `missing_provider`.
  We do not use it: outbound HTTPS belongs to the agent service.
- pgvector works through `sql.pg` by casting text: `$1::text::vector`.
- PostgreSQL password login needs `crypto.Unaudited`; without TLS, also provide `tls.Disabled`.
- `blood pkg add NAME --dry-run` prints the exact `Dep` and `Grant` lines to copy.
- Container builds need Clang and `BLOOD_CPU=generic` to run on other machines.
