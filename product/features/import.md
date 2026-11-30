---
title: "Import"
status: synced
author: ""
last-modified: "2026-11-30T10:00:00.000Z"
version: "1.1"
---

# Import

Accounts arrive from the phone in two shapes, and one command reads both:

```bash
totp import < migration.txt      # one URI per line, or one export URI
totp import                      # at a terminal: prompts, reads until an empty line
```

Both are **paste, not camera**. A camera costs a system dependency (zbar, OpenCV) and a build step,
and buys nothing: every QR the phone can show is a line of text to any reader that displays what
it decoded.

## The two shapes

**The export QR — `otpauth-migration://offline?data=<base64 protobuf>`.** Google Authenticator's
*Transfer accounts → Export accounts* produces one or more QR codes whose payload is this URI. The
base64 is a protobuf `MigrationPayload` holding **every account the phone has**, with name, issuer,
seed, and parameters. Decoding it is a hand-rolled wire-format reader over the bytes — varints,
length-delimited fields, tag skipping — with no protobuf dependency:

| Field | Meaning | Mapping |
| --- | --- | --- |
| 1 (bytes) | the seed, **raw key bytes** — not base32 text | base32-encoded for the store |
| 2 (string) | account name | shown in the app |
| 3 (string) | issuer | shown in the app |
| 4 (enum) | 0 unspecified, 1 SHA-1, 2 SHA-256, 3 SHA-512, 4 MD5 | 0 → SHA-1; 4 and anything else refused |
| 5 (enum) | 0 unspecified, 1 six digits, 2 eight | 0 → six |
| 6 (enum) | 0 unspecified, 1 HOTP, 2 TOTP | 0 → TOTP; 1 triggers the skip |
| 7 (varint) | HOTP counter | only read for the skip message |

The field numbers are the ones every decoder of this format agrees on, and the wire carries the
**key bytes**, not the base32 text the phone displays. Both of those were wrong in the first
version, and the tests could not see it because they built their fixtures with the same mistake —
the reason one fixture is now shaped from the schema and asserts its expected values
independently (BUG-001).

**The field is the key, always.** Base32 is how a seed is displayed and stored, never something
inferred from the bytes: a service may generate a key that *is* a base32-looking string, and the
phone uses those bytes as the key. An earlier version guessed between the two spellings by
content and decoded such a key into different bytes, producing plausible codes the phone never
shows — a failure with no error in it, caught only by comparing against the phone, which the
`--at` sweep makes possible (BUG-004).

**Unknown fields are skipped, wire-type aware**, at every level — a future Google payload with an
extra field imports the accounts it can rather than failing whole. The top-level message skips
`version`, `batch_size`, `batch_index` and anything else the same way. The base64 itself is
decoded leniently: url-safe or standard alphabet, padded or not, whitespace ignored. The `data`
parameter is percent-decoded but **not** form-decoded: an unescaped `+` there is a base64
character, not a space, and a form parser corrupts the payload before the decoder sees it
(BUG-002).

**The setup URI — `otpauth://totp/Issuer:Name?secret=…&issuer=…&digits=…&period=…&algorithm=…`.**
The URI behind the QR a service shows at enrollment, offered as "can't scan?" text on most setup
screens. One line, one account: label parsed and percent-decoded, the `Issuer:` prefix split from
the name, query parameters applied with the same defaults as the store. `counter` is required for
`otpauth://hotp/` — which is then skipped like the export's HOTP accounts, for the same reason.

## HOTP is refused, on purpose

An exported account stays on the phone. A TOTP account works from both devices — each computes the
same code from the same seed and the clock. A **HOTP** account has a counter that advances on every
use: the first code the CLI generates desyncs it from the phone, and whichever device is behind
starts being rejected by the server. Importing a shared HOTP account is a way to break the login it
was meant to complete, so those accounts are skipped with a warning naming the account and the
reason, and the import continues.

## Naming

An account needs a name the agent can type, and the phone's labels are not that: `GitHub:
mario@example.com` is a display string, not a word. Import derives the name as a **slug of the
label's name part** — lowercase, spaces and underscores to dashes, anything else dropped, dashes
collapsed — and records the full issuer and label as metadata. `GitHub: mario@example.com` becomes
`mario-example-com` with `issuer = "GitHub"`. A label with no usable name falls back to the
issuer's slug; an account with neither is refused for that line, not for the whole import.

A slug that collides with an existing name is **refused, not silently replaced** — the phone may
hold two accounts for the same service, and picking one is not the importer's call. `--force`
replaces, and says so per line.

## What one import reports

One line per outcome, on stdout, in order:

```
imported mario-example-com (GitHub: mario@example.com)
skipped bank-1 (HOTP: a shared counter desyncs from the phone that exported it)
refused mario-example-com (already stored; pass --force to replace it)
```

then a summary — `3 imported, 1 skipped, 1 refused` — and, on stderr, the count of accounts that
came out of a migration payload. The exit code is **1 when any line was refused**, 0 otherwise:
a partial import that stored what it could is a success with a report, not a failure that undoes
itself. A refused line is the only failure that is the caller's decision to make.

`import` is a **human's command**, like `add`: it is the moment every seed on the phone passes
through the agent's stdin, so the agent must never run it on its own initiative. The skill says so,
and so does the missing-account error.
