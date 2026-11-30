---
title: "Architecture"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Architecture

The stack mirrors the use-computer project. All code lives under `code/` in a **src layout** at
`code/src/totp_cli`.

## Layers

```
cli.py            typer app, argv rewriting, text on stdout, exit codes
otp.py            pure: base32 seed decode, HOTP, TOTP, seconds remaining
uris.py           pure: otpauth:// and otpauth-migration:// parsing
migration.py      pure: protobuf wire decode → ParsedAccounts
accounts.py       the encrypted store, the environment layer, name rules
errors.py         the hierarchy, each error carrying its remedy
render.py         pure: the column views
skill/
  __init__.py     install/update/remove/status, marker ownership
  SKILL.md        package data, shipped in the wheel
```

Dependencies point downward only. `otp`, `uris`, `migration` and `render` are pure — no disk, no
clock, no crypto — and are the easiest things in the codebase to test: `otp` against the RFC's own
vectors, `uris` and `migration` against strings built by hand, `render` against a literal.

## The pure core

Everything with a right answer that does not depend on the machine is a function of its arguments:

- `otp.decode_seed`, `otp.hotp`, `otp.totp`, `otp.seconds_remaining` — RFC 4226/6238, the clock
  passed in as a number so no test ever sleeps.
- `uris.parse_otpauth`, `uris.parse_migration_uri` — URI text to `ParsedAccount`, all leniency
  (padding, case, percent-encoding) decided and tested here.
- `migration.decode` — bytes to `MigrationPayload`, wire-type-aware unknown-field skipping, enum
  mapping with the unmappable values refused.

The wait in `code` is the one place time becomes observable, and it is assembled in the command
layer from `seconds_remaining` plus an injected `time.sleep`/`time.time`: the decision is
testable with a fake clock at the boundary, and the boundary is a two-line function.

## The store

`accounts.py` is the only module that reads or writes anything. It owns:

- the Fernet key lifecycle (mint on first write, never on read);
- the TOML round-trip, which only ever sees ciphertext;
- the environment layer and its resolution order;
- the name rules, including the reserved command names — enforced at write time, because the
  default command makes a colliding name permanently unreachable and the moment to refuse it is
  the moment it is chosen.

A store read is one account at a time, `StoredAccount` or nothing: no function returns every seed
at once, the same invariant `list` enforces by returning `AccountEntry`.

## The error hierarchy

`TotpError` at the root, one class per refusal, and each message ends with what the caller should
do next: the command to run, the constraint broken, the remedy. The hierarchy is imported by
`errors.py`'s consumers and imports nothing from them — it is the bottom of the stack, so any
module can raise with the remedy attached rather than a string at the call site.

## The skill

`skill/` is a verbatim structural port of use-computer's: the frontmatter marker proves ownership,
the scope resolution follows the layout the target already uses, and `install` refuses to touch
anything it cannot prove is its own. The bundled `SKILL.md` is package data and force-included in
the wheel; a copy at the repository root would not ship.

## Testing posture

No test needs a phone, a camera, a network, or thirty real seconds. The RFC vectors cover the
crypto; hand-built protobuf bytes cover the migration decoder; a fake clock covers the wait; an
isolated XDG home covers the store; a `CliRunner` covers the contract. The only thing left
untested is the actual passage of time, and trusting `time.sleep` is cheaper than testing it.
