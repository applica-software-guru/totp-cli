---
title: "Vision"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Vision

`totp` completes the half of a login an autonomous agent cannot otherwise reach. A password can be
typed from a secret store; the second factor is six digits on a phone in somebody's pocket. This
tool holds those accounts — imported once from Google Authenticator — on the machine the agent runs
on, and hands over the code for the window it is asked in.

## The pair

`totp` is the second half of a pair:

- **use-computer** types the password from its secret store, and never reads it.
- **totp** supplies the second factor the password is not.

The two compose in one shell line, and the code never enters the conversation:

```bash
use-computer type --text "$(totp code github)"
```

Both are driven by another AI agent through a CLI that writes text on stdout and diagnostics on
stderr, with exit codes of 0 for success, 1 for failure and 2 for bad usage. Neither tool decides
what to do; they are precise instruments for an agent that does.

## Three problems define the design

### 1. The seed is a permanent credential

A password can be rotated; a TOTP seed can only be replaced by re-enrolling the service, and the
Google Authenticator export hands over **every account at once**. So the seed is treated the way a
private key is: encrypted at rest, read from stdin and never from an argument, never printed, never
echoed in an error, and never in the agent's context. An account is added once by the person at the
machine; the agent only ever sees the derived code, which is worth exactly one login and thirty
seconds. See [features/safety.md](features/safety.md).

### 2. Time is the adversary

A code is valid for one step — thirty seconds by default — and a code that expires while it is being
typed is rejected exactly like a wrong seed: the agent cannot tell the two apart, retries blind, and
on some services trips a rate limit doing it. So `code` guarantees a minimum remaining validity
(5 seconds by default) by waiting for the next step when the current one is nearly over, and says on
stderr that it waited. Half a minute of silence is cheaper than a failed login cycle. See
[features/code-generation.md](features/code-generation.md).

### 3. The code must be composable

stdout is the digits and nothing else — no trailing newline, so a pipe receives the exact bytes and
`$(totp code github)` drops straight into another tool's argument. Validity and the wait that
happened are diagnostics on stderr. `--format json` is one flag away for a program that wants the
envelope. See [features/cli.md](features/cli.md).

## A drop-in Google Authenticator

Accounts arrive the way the phone can give them up: the **export QR** (`otpauth-migration://` with
the whole account list inside) or a single **setup URI** (`otpauth://totp/…`). Importing is a paste,
not a camera: the payload is text once any QR reader shows it, and a camera would cost a system
dependency for nothing. HOTP accounts are refused on import — an exported counter desyncs from the
phone the moment it is used. See [features/import.md](features/import.md).

## Non-goals

- **Replacing the phone.** The phone keeps working; this is a second device, which TOTP allows
  natively — both compute the same code from the same seed.
- **Being a password manager.** Passwords live in use-computer's secret store; this holds only
  second factors.
- **Camera or screen QR decoding.** The import path is text. No zbar, no OpenCV, no build step.
- **HOTP.** Counter-based codes cannot be shared with the phone that exported them.
- **Cloud sync or backup.** The store is the machine's; a synced seed file is the leak this design
  exists to prevent.
- **Deciding when 2FA is needed.** The agent reads the login form; this answers when asked.

## Agent Notes

- The stack mirrors the use-computer project; carry over its patterns and conventions rather than
  inventing new ones. See [system/architecture.md](../system/architecture.md) and
  [system/tech-stack.md](../system/tech-stack.md).
- All code lives under `code/` in a src layout at `code/src/totp_cli`.
