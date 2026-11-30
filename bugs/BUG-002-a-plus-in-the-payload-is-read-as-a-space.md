---
title: "An export whose base64 contains + or / is refused as 'Excess padding not allowed'"
status: resolved
author: "user"
created-at: "2026-11-30T00:00:00.000Z"
---

# An export containing standard-alphabet base64 is refused

## What happens

```
refused 'otpauth-migration://offline?data=CiwKFGYdCj+bEYK' (the payload is not decodable base64
(Excess padding not allowed))
```

A migration URI whose `data` parameter is **standard** base64 — the alphabet that includes `+`
and `/` — never decodes.

## Why

The query string is parsed with `urllib.parse.parse_qsl`, which applies `application/x-www-form-urlencoded` rules: an unescaped `+` means a **space**. A base64 payload containing `+` therefore
arrives with characters replaced, and the decoder — which strips whitespace, correctly, for the
line-wrapped spelling — silently loses them. The result is a string of the wrong length with
padding in the wrong place, hence "Excess padding".

Google emits the URL-safe alphabet (`-`, `_`), which is why the manual test passed while this
path stayed broken. `decode_lenient_base64` already accepted both alphabets; the corruption
happened one step earlier, in query parsing.

## What it should do

The `data` parameter is percent-decoded but **not** form-decoded: `+` is a base64 character
there, never a space. Both alphabets decode; padding is optional; whitespace is still ignored.

## How to prevent it recurring

A test that builds a payload whose base64 is made to contain `+` and `/`, and asserts the round
trip through `parse_migration_uri` — a fixture that fails today.
