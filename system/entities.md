---
title: "Entities"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Entities

Every data model is a pydantic 2 model. **Result models are frozen** — once a code has been
generated, what it was does not change.

### Algorithm

An enum: `sha1` | `sha256` | `sha512`. The three RFC 6238 names, lowercased, as they appear in the
store and on the command line. The HMAC digest is chosen from it; anything else is a usage error
before any crypto runs.

### DigitCount

An enum of the two RFC 6238 digit counts, whose values are their numbers — `"6"` | `"8"`, as
every TOTP tool spells them and as the store keeps them. An enum rather than a bare int, so an
impossible
value (`--digits 7`) is a usage error at parse time rather than a zero-padded oddity at generation
time.

### Account

One enrolled account, without its seed — what `list` and every metadata path is allowed to know:

- `name: str` — the key the agent calls; `^[A-Za-z0-9][A-Za-z0-9_-]*$`, never a command name
- `issuer: str | None` — display metadata, from the URI label or the `--issuer` flag
- `digits: DigitCount` — `"6"` by default
- `period: int` — seconds, 30 by default, 1–3600
- `algorithm: Algorithm` — `sha1` by default
- `added_at: datetime | None` — UTC, from the store; `None` for an environment-layer account

### StoredAccount *(frozen)*

`Account` plus `seed: SecretStr`. Exists only inside `accounts.py` and the `code` command's frame:
the type that can derive a code. Being its own model, and frozen, means no function that takes an
`Account` can accidentally reach a seed.

### AccountEntry

`Account` plus `store: Literal["global", "env"]`. One row of `list`. A name present in both layers
is reported once, as the environment one — which is the one resolution would use, and reporting
the shadowed copy would be reporting an account whose code nothing will ever generate.

### Code *(frozen)*

What `code` computes:

- `account: str`, `issuer: str | None` — echoed for the envelope
- `code: str` — the digits, zero-padded
- `valid_seconds: float` — the remainder of the step, after any wait
- `period: int`, `digits: int`, `algorithm: Algorithm`
- `generated_at: datetime` — UTC

### OtpKind

An enum: `totp` | `hotp`. Exists only in import parsing: every account that survives into the
store is `totp`, and `hotp` is the value that triggers the skip.

### ParsedAccount

One account out of a URI, before it is stored:

- `kind: OtpKind`
- `name: str | None` — the label's name part, as written
- `issuer: str | None`
- `secret: SecretStr` — base32 text, validated on parse
- `digits: DigitCount`, `period: int`, `algorithm: Algorithm`
- `counter: int | None` — HOTP only, used in the skip message
- `source: Literal["otpauth", "migration"]`

### MigrationPayload

`accounts: tuple[ParsedAccount, …]` and `errors: tuple[str, …]` — the decoded export, with the
accounts that had to be refused carried as sentences so `import` can report them as refused
lines. One malformed account does not hold the readable ones hostage: everything that decodes
imports, everything that does not says why, and unknown fields are skipped wire-type aware at
every level.

### SkillState *(frozen)*

Where the skill is, and whether it matches the bundled copy: `scope`, `path`, `installed`,
`owned`, `up_to_date`, and a `status` derived from them (`missing` / `foreign` / `outdated` /
`up-to-date`). Mirrors the use-computer model so the commands behave identically.

## Agent Notes

- The seed crosses module boundaries only as `SecretStr`, and only into `otp` functions as bytes.
- `ParsedAccount.secret` holds base32 *text*, produced from the wire's raw key bytes and never
  inferred from their content: a key may legitimately look like base32 (BUG-004).
  No model ever carries `seed: str`.
- `list` output is `AccountEntry`; there is no model that combines a seed with more than one
  account at a time.
