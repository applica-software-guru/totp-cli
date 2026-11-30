---
title: "Interfaces"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Interfaces

## CLI

Console script: `totp`. A **default command** lets a bare account name work alongside subcommands,
implemented by rewriting `argv` in the entry point: a first word that is a known command or starts
with `-` is left alone, anything else becomes `totp code <word>`.

### Commands

```
totp [code] [NAME] [--min-validity SECONDS] [--no-wait] [--at EPOCH] [--format text|json]
totp add NAME [--issuer STR] [--digits 6|8] [--period SECONDS]
              [--algorithm sha1|sha256|sha512]
totp import [--force]
totp list [--format text|json]
totp rm NAME
totp skill install|update|remove|status [--scope user|project|agents|claude]
                                        [--dir PATH] [--force] [--format text|json]
totp --version
```

### `code`

The account name may be omitted when exactly one account is stored. `--min-validity` (default 5)
waits across the step boundary when fewer seconds remain, at most one step, and is a usage error
at or above the account's period; `--no-wait` is `--min-validity 0`; `--at EPOCH` generates
for an explicit Unix moment and skips the wait, which is how a caller proves a clock disagreement
instead of guessing at one.

stdout, text: the digits, no trailing newline. When a wait happened, one line on stderr:
`waited 4.1s for a fresh code`. JSON: the `Code` model as an object.

### `add`

The seed is read from stdin — a getpass prompt at a terminal, the piped bytes otherwise — and
never accepted as an argument. Storing over an existing name replaces it. stdout, one line:

```
stored github: 6 digits, 30s, sha1 — current code 830123, valid 21s; check it against your app
```

An unusable seed (bad alphabet, under 80 bits) is a usage error naming the reason.

### `import`

Reads URIs from stdin, one per line — at a terminal it prompts and reads until an empty line.
Each line is `otpauth://…` or `otpauth-migration://offline?data=…`; blank lines and `#` comments
are ignored. One stdout line per account, in order:

```
imported mario-example-com (GitHub: mario@example.com)
skipped bank-1 (HOTP: a shared counter desyncs from the phone that exported it)
refused mario-example-com (already stored; pass --force to replace)
```

then a summary `3 imported, 1 skipped, 1 refused`. Exit 1 when any line was refused; 0 otherwise.
`--force` replaces same-name accounts instead of refusing them.

### `list`

Aligned columns, one row per account, `--format json` as an array of `AccountEntry` objects:

```
name              issuer    digits  period  algorithm  added-at             store
github            GitHub    6       30      sha1       2026-11-30T08:41:00Z global
mario-example-com GitHub    6       30      sha1                            env
```

Empty store: `no accounts stored`.

### `rm`

Removes one account. stdout: `removed github from ~/.config/totp-cli/accounts.toml`. A missing
name exits 1 with the error on stderr.

### `skill`

Answers in text — `install project up-to-date /path/to/SKILL.md` — one action word, scope, status,
path. Refuses to touch any directory whose `SKILL.md` does not carry the `x-skill-id: totp`
frontmatter marker; `install` refuses to overwrite without `--force`; `remove` removes the
directory when it is left empty.

### Contract, everywhere

- stdout is text and machine-readable; `code` stdout is exactly the digits.
- stderr: prompts, diagnostics, errors. Nothing a pipe would want.
- Exit codes: `0` success, `1` failure, `2` bad usage.
- `--format json` on `code`, `list` and `skill` commands only, printed with `json.dumps`.

### Environment

| Variable | Meaning |
| --- | --- |
| `TOTP_CLI_KEY_FILE` | where the Fernet key lives, instead of the XDG data directory |
| `TOTP_CLI_ACCOUNT_<NAME>` | a seed for `<NAME>` (dashes→underscores), plaintext, default parameters |
| `XDG_CONFIG_HOME` / `XDG_DATA_HOME` | relocate the store and the key |

Resolution is environment account, then store account. There is no configuration file.

## Python API

Under the CLI, importable and typed:

```python
from totp_cli.accounts import Accounts, check_name
from totp_cli.migration import decode as decode_migration  # → MigrationPayload(accounts, errors)
from totp_cli.otp import hotp, seconds_remaining, totp, decode_seed
from totp_cli.uris import parse_otpauth, parse_migration_uri
from totp_cli.errors import TotpError, AccountNotFoundError, SeedError
```

`Accounts().resolve("github")` → `StoredAccount`; `.entries()` → `list[AccountEntry]`;
`.put(account, seed)`; `.remove(name)`. Every function takes its clock or paths as arguments
where time or the filesystem is involved, so nothing needs monkeypatching to be tested.

## The skill file

`skill/SKILL.md`, frontmatter:

```yaml
name: totp
description: <one paragraph: what it does, when to reach for it, the rules that carry a judgement>
x-skill-id: totp
x-skill-version: "1"
```

Sections, in order, each stated once where it is needed:

1. **Do this first** — `totp code NAME`, bare `totp NAME`, and the composition with `type --text`.
2. **What a code is worth** — one step, one use, the freshness guarantee, call it right before
   typing.
3. **The contract** — stdout, stderr, exit codes, `--format json` costs more than it gives.
4. **Where accounts come from** — `totp list`; never `add`/`import` yourself; never ask for a seed
   or an export URI in the conversation; relay the error's one sentence instead.
5. **When it refuses** — missing account, unreadable store, refused import lines, and what each
   means the caller should do.
6. **Retrying a rejected code** — once, with a fresh one; then stop, because the next thing past a
   wrong seed is a lockout.

A test asserts every command and flag the skill mentions exists on the command it is claimed for.
