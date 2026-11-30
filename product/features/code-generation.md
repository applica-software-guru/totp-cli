---
title: "Code Generation"
status: synced
author: ""
last-modified: "2026-11-30T11:00:00.000Z"
version: "1.1"
---

# Code Generation

The command the agent actually runs:

```bash
totp code github
totp github          # `code` is the default command
```

stdout is the digits and nothing else — `830123`, no trailing newline, so a pipe receives the exact
bytes. Everything else about the call is a diagnostic on stderr. `--format json` returns the
envelope instead: `account`, `issuer`, `code`, `valid-seconds`, `period`, `digits`, `algorithm`,
`generated-at`.

## What it computes

RFC 6238 over RFC 4226, on the standard library alone — `hmac`, `hashlib`, `struct`, `base64`:

- the step counter is `floor(unix_time / period)`, with **period 30 seconds by default** and
  configurable per account;
- the code is HOTP(K, step), dynamic truncation, modulo `10^digits`, zero-padded — **6 digits by
  default, 8 supported**;
- the HMAC is **SHA-1 by default**, SHA-256 and SHA-512 supported, because those are the three
  Google Authenticator emits and RFC 6238 names.

The seed is **base32**, decoded leniently: uppercase or lowercase, with or without padding, with
whitespace ignored — the three spellings a service's setup screen and a phone's export produce. A
character outside the alphabet, or a seed shorter than 10 bytes (80 bits), is refused with the
reason; Google's own seeds are exactly 80 bits, so shorter than that is a typo, not a choice.

The vectors in RFC 6238 appendix B are the tests: every algorithm, the boundary times, 8-digit
truncation. No code ships that disagrees with the RFC's own numbers.

## The freshness guarantee

A code is valid for the remainder of its step. A code with two seconds left is worse than no code:
the agent types it, the form rejects it, and the rejection is indistinguishable from a wrong seed —
so the agent retries the login, sometimes into a rate limit, for a failure that was already decided
before the keystroke landed.

`code` therefore refuses to hand over a code it cannot stand behind:

- `--min-validity SECONDS` (default **5**): if fewer seconds than that remain in the current step,
  the tool sleeps across the boundary and emits the **next** step's code instead.
- The wait is at most one step, and happens at most once per call. It is not a loop: after one
  sleep the code has a whole step ahead of it, and a clock that has drifted further than that is a
  problem the skill handles, not one a sleep can.
- `--no-wait` is `--min-validity 0` — take whatever window is current, for a caller that knows
  better.
- A value of `--min-validity` greater than or equal to the account's period is a **usage error**:
  no code is ever valid that long, and pretending otherwise would hang the call.

When a wait happens, one line says so on stderr — `waited 4.1s for a fresh code` — because half a
minute of silence looks like a hang to a caller that did not expect it. The seconds remaining are
in the JSON envelope; the text caller does not need them, because the guarantee has already been
made on its behalf.

## Which account

`code` takes the account name as an argument, exactly. There is no substring or prefix matching: a
typo must fail loudly, not resolve to a neighbour.

The name may be omitted when the store holds **exactly one** account — there is nothing to
disambiguate, and `totp` with one account enrolled should just work. With several, omitting it is
an error that names the count and points at `totp list`; with none, it is the missing-account
error that tells the agent what to ask the user for.

## Diagnosing a clock that disagrees with the phone

`--at EPOCH` generates the code for a given Unix moment instead of now, and skips the freshness
guarantee: an explicit moment is not a caller that needs a code to type. It exists for one
question — *the phone shows a different number, whose fault is it?* — and it answers it by
letting the caller sweep the neighbouring steps:

```bash
now=$(date +%s)
for d in -60 -30 0 30 60; do echo "$d: $(totp code github --at $((now + d)))"; done
```

If the phone's number appears at `-30` or `+30`, the seed and the parameters are right and the
machine's clock is off by that much: nothing about the account is wrong, and no amount of
retrying will help. If the number appears nowhere in the sweep, the seed or the parameters
differ from what the phone holds, and the account has to be added again.

## The clock

The step is derived from the system clock. There is no NTP check, no network call, and no drift
correction: agent machines are routinely offline, and a tool that phones home to check the time has
stopped being a drop-in. Servers accept the previous and next step (±1) in the common case, so a
healthy clock never notices; a machine minutes off will fail every code, and the skill's guidance
for "every code is rejected" is to check the clock — after one retry, not after ten.

## Agent Notes

- The wait is the reason not to call `code` speculatively at the start of a task and hold the value:
  the guarantee is fresh at the moment of the call, and typing happens later. Call it immediately
  before the keystroke. The skill says this once, at the point of use.
- `totp` with no arguments shows help rather than the only account's code: a bare invocation is
  discovery, not a guess.
