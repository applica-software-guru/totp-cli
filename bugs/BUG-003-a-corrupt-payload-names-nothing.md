---
title: "A corrupt payload says 'not decodable base64' and leaves the caller guessing"
status: resolved
author: "user"
created-at: "2026-11-30T00:00:00.000Z"
---

# A corrupt payload says "not decodable base64" and leaves the caller guessing

## What happens

```
refused 'otpauth-migration://offline?data=ClAKEEZFTzRRRFJ' (the payload is not decodable
base64 (Only base64 data is allowed))
```

The caller has no way to tell a truncated paste from a double-encoded URI from a mangled shell
quoting — three different mistakes with three different remedies, and the message names none of
them. The one that actually happens is double encoding: something between the QR and the
terminal turned `%` into `%25`, so `%3D%3D` arrives as `%3D%3D`'s own escape and a literal `%`
reaches the decoder.

## What it should do

Name the first character that is not base64 and where it is, and when it is a `%`, say plainly
what that means and what to do:

```
the payload is not decodable base64: '%' at offset 118 is not base64. A literal % means the URI
was percent-encoded twice (% became %25) -- paste it again from the source, or put it in a file
and pipe the file
```

## Why it matters

This is the one failure in the tool that is *always* the caller's input, never the account, and
it is the one that happens while a human is holding a phone and a terminal at once — on Windows
and PowerShell, where quoting rules are another trap entirely. An error that names the character
turns a guessing session into a one-line fix.

## How to prevent it recurring

Tests for a `%` in the payload, for a truncated one, and for one with a character outside the
alphabet, each asserting the message names the offending byte.
