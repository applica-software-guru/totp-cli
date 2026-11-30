---
title: "CLI"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# CLI

Console script: `totp`. Seven commands, no profiles, no configuration file — the whole surface:

```
totp [code] NAME     the code, now, with the freshness guarantee
totp add NAME        store an account (seed on stdin)
totp import          read otpauth / migration URIs from stdin
totp list            names and parameters, never a seed
totp rm NAME         remove an account
totp skill …         install the agent skill
totp --version
```

## The contract

- **stdout is text.** One line per command, or the read you asked for. `code` writes the digits
  and nothing else — no trailing newline, so a pipe receives the exact bytes.
- **stderr** is diagnostics and errors, and the only place a human is ever addressed: getpass
  prompts, the wait line, warnings.
- **exit codes**: `0` success, `1` failure, `2` bad usage. This is the signal to branch on.
- **`--format json`** is asked for, never inferred from `isatty()`. Agents run under a pty often
  enough that switching format on them would fail as a parse error far from its cause, on the
  caller least able to diagnose it. It exists on `code`, `list` and the `skill` commands.
- JSON is printed with plain `json.dumps`. rich soft-wraps long strings and can emit a newline
  inside a JSON string, which corrupts the output an agent parses. rich is used only for
  human-facing text, and only on stderr.

## The default command

`code` is what a caller types most, so `totp NAME` is `totp code NAME`, implemented by **rewriting
argv in the console-script entry point** — never by subclassing `TyperGroup`, because typer 0.27
stopped being click-based and that approach breaks silently.

The rewrite is conservative: a first word that is a known command is left alone, a first word
starting with `-` is left alone (a flag belongs to the app), and anything else becomes the
argument of `code`. A mistyped command therefore answers as an account name — `totp lsit` says
"no account named 'lsit'" — and that is the trade, stated rather than hidden: a bare word can
only ever mean one thing, and the thing it means is an account. The other side of the same coin
is that an account can never be named like a command — the store refuses those names at write
time, because the word would always mean the command

## Errors

Every error carries what the caller needs to do next, and exits 1: the command to run
(`Ask the user to run totp add x`), the constraint broken (`--min-validity must be below the
account's 30s period`), the remedy (`store it again from the phone`). Bad usage — an unparseable
flag, an impossible option value, a missing argument — exits 2.

Error text is plain, with no markup that needs stripping: it is read by a model, and the
colour-escape characters that make it pretty for a terminal make it noisy for everyone else.

## Version

`--version` prints `totp 0.1.0` and exits 0 — text, like everything else. The version comes from
the distribution metadata through `importlib.metadata`, keyed by the distribution name, which
differs from the command: `totp-authenticator-cli`.

## No config command

There is nothing to configure: one store, one key file, two environment variables
(`TOTP_CLI_KEY_FILE`, `TOTP_CLI_ACCOUNT_*`). A `config show` that listed four values would be a
second place to look for the same answer. When resolution misbehaves, the error message names the
path it read; that is the whole configuration surface.

## Agent Notes

- Help is `totp --help` and `totp <command> --help`; no command is hidden from it.
- The JSON envelope for `code` is for programs. An agent pays three times the tokens for it and
  gets nothing it can use that the text does not already say — the guarantee about freshness is
  enforced, not reported.
