---
title: "A key that looks like base32 text is decoded instead of used as the key"
status: resolved
author: "user"
created-at: "2026-11-30T00:00:00.000Z"
---

# A key that looks like base32 text is decoded instead of used as the key

## What happens

An export imports cleanly, reports the right parameters, and then generates a code the phone
never shows:

```
$ totp fiatauto-ta37053
067640          # the phone, in the same step, shows 949324
```

Sweeping the neighbouring steps with `--at` finds nothing, and neither does trying eight digits,
sixty-second steps or SHA-256. The account looks correct and is useless.

## Why

`secret` carries **raw key bytes**. This service generates its key as a 16-character base32
string and the phone uses those bytes as the key — `FEO4QDRDFX3T5JWY`, all of them in the base32
alphabet, which makes the field indistinguishable from the base32 *text* spelling at a glance.

The decoder added in BUG-001's fix guessed between two spellings by content: bytes that are all
ASCII and all inside the base32 alphabet were taken to be text and decoded. For this account
that turned the 16-byte key into 10 different bytes, so every code was wrong — and wrong in the
quietest possible way: a valid six-digit number, for the right account, at the right moment.

The guess was invented for tolerance, with no real sample behind it. Both real exports seen so
far carry raw bytes. This one carries raw bytes that happen to look like text, which is exactly
the case the guess cannot survive.

## What it should do

The field is the key. Always. Base32 is the *display* spelling the store uses, not something to
be inferred from the bytes:

```
$ totp fiatauto-ta37053
949324          # identical to the phone
```

## How to prevent it recurring

A fixture whose secret is 16 ASCII characters from the base32 alphabet, asserting the key is
those bytes — not their decoding. And the sweep with `--at` is what made this visible at all: a
wrong key produces a perfectly plausible code, so only comparing against the phone can catch it.
