---
title: "A real Google Authenticator export is misread: the account arrives as HOTP with eight digits"
status: resolved
author: "user"
created-at: "2026-11-30T00:00:00.000Z"
---

# A real Google Authenticator export is misread

## What happens

Importing a real export — the `otpauth-migration://offline?data=…` URI a phone produces —
produces an account with the wrong type, digit count and algorithm. A genuine TOTP account,
SHA-1, six digits, is read as **HOTP with eight digits**, so `import` skips it:

```
skipped admin@calendula.guru (HOTP: a shared counter desyncs from the phone that exported it)
```

## Why

Two independent mistakes in `migration.py`, and the test suite could not see either because it
built its payloads with the same wrong assumptions it was testing.

### 1. The field numbers were shifted

`MigrationPayload.OtpParameters` numbers its fields, in the schema every decoder of this format
agrees on:

| field | meaning |
| --- | --- |
| 1 | `secret` (bytes) |
| 2 | `name` |
| 3 | `issuer` |
| 4 | `algorithm` enum — 0 unspecified, 1 SHA-1, 2 SHA-256, 3 SHA-512, 4 MD5 |
| 5 | `digits` enum — 0 unspecified, 1 six, 2 eight |
| 6 | `type` enum — 0 unspecified, 1 HOTP, 2 TOTP |
| 7 | `counter` (HOTP only) |

The implementation had `4 = type`, `5 = algorithm`, `6 = digits`. Decoding a real payload whose
fields are `4 = 1, 5 = 1, 6 = 2` under that mapping gives `type = 1 (HOTP)`, `algorithm = 1
(SHA-1)`, `digits = 2 (eight)` — plausible enough to look like an answer, which is why nothing
failed loudly.

### 2. The secret is raw bytes, not base32 text

`secret` is `bytes` carrying the **key itself** (20 bytes for a 160-bit secret). The
implementation decoded it as ASCII base32 — so a real export would have been refused as "not
base32 text" even with the field numbers fixed. Base32 is only the *display* spelling
(`MYBRPWAHV7VIN4ZDC2ECYVWR43VAARZJ`); the wire carries the bytes.

## What it should do

`import` reads a real export as SHA-1, six digits, TOTP, and stores it:

```
imported admin-calendula-guru (Calendula: admin@calendula.guru)
1 imported, 0 skipped, 0 refused
```

## Why the tests missed it

`tests/test_migration.py` assembled payloads with helpers written against the same wrong field
map, and used base32 *text* in the secret field. Every assertion passed; the phone was never in
the loop. A hand-built fixture proves only that the builder and the parser agree, which is the
one thing that was never in doubt.

## How to prevent it recurring

- One test carries a payload **shaped exactly like a real export** — raw bytes, fields
  4/5/6, and the top-level `version`/`batch_size`/`batch_index` trailer — with the expected
  values spelled out independently of the builder, so the builder cannot vouch for the parser.
- The base32-text spelling is still accepted, because other exporters emit it, but it is no
  longer the only thing tested.
