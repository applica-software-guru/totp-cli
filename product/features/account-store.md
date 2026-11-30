---
title: "Account Store"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Account Store

One global store, on the machine the agent runs on:

```bash
totp add github --issuer GitHub     # seed read from stdin, never an argument
totp list                           # names and parameters; never a seed
totp rm github
```

## Where it lives

- `~/.config/totp-cli/accounts.toml` — the store, **mode 0600**, in the XDG config directory,
  overridable with `XDG_CONFIG_HOME`.
- `~/.local/share/totp-cli/account.key` — the Fernet key, **mode 0600**, in the XDG **data**
  directory, overridable with `TOTP_CLI_KEY_FILE`.

The key sits deliberately **not beside the ciphertext**. This does not stop a process running as
the user — which could read both, and could more simply just run `totp code` — but it stops a
`~/.config` that gets synced, committed to a dotfiles repository, or pasted into a bug report from
carrying usable seeds. Whatever copies one directory does not copy the other.

The store is encrypted with **Fernet**, and `cryptography` is a core dependency, not an extra: a
store that is *sometimes* encrypted is not a property anybody can plan around, and `cryptography`
ships wheels for every platform and Python this package supports, so there is no build step to
fail and no reason to make the property optional.

The TOML carries only ciphertext and metadata:

```toml
[accounts.github]
seed = "gAAAAA…"        # encrypted
issuer = "GitHub"
digits = 6
period = 30
algorithm = "sha1"
added-at = "2026-11-30T08:41:00Z"
```

Files are created private **at creation** — `os.open` with `O_CREAT` and mode 0600, not a chmod
afterwards, which leaves a window in which the file is world-readable and what is readable in that
window is either the seed or the key to it.

## `add` — the human's command

```bash
totp add NAME [--issuer STR] [--digits 6|8] [--period SECONDS] [--algorithm sha1|sha256|sha512]
```

The seed arrives on **stdin**: a getpass prompt when there is a terminal, the piped bytes when
there are not. Never an argument — an argument is visible in `ps` for the life of the process and
written to the shell history verbatim, which is the same reason `import` reads URIs from stdin too.

Re-adding a name that exists **replaces** it. Rotating a seed must not require a second command, or
it gets done by editing the file — which is how a seed ends up in an editor's undo history.

After storing, `add` prints the **current code** for the account it just wrote, with the seconds it
has left: the person adding it has the phone open at that moment, and comparing the two is the only
verification the whole enrollment has. A code is not the seed — it is worth one login and thirty
seconds, and this is the one place it is worth showing unprompted.

## `list` and `rm`

`list` prints one row per account — `name`, `issuer`, `digits`, `period`, `algorithm`, `added-at`,
`store` — as aligned columns, and never a seed. The account list is the map, not the territory:
which services have a second factor here is not a secret, and an agent needs the names to call.
`--format json` returns the same rows as objects.

`rm NAME` removes one account and says which store it left. There is no `--force`: removing is
recoverable — the phone still holds the account, and re-adding is one command.

## The environment layer

`TOTP_CLI_ACCOUNT_<NAME>` supplies a seed directly — a container or CI machine with no human to
answer a prompt, seeded by its deployment. Dashes in the name become underscores. The value is
plaintext base32 and the account takes the default parameters (SHA-1, 6 digits, 30 seconds);
anything else belongs in the file store. Resolution order is **environment, then file store**.

This is plaintext by design, and the documentation says so: the environment of a process is
readable by that process and its children, and pretending otherwise would be theatre. What it buys
is a machine where the seed never touches disk.

## No project store

There is one store per user, and no per-project one, deliberately. An account is a fact about the
person, not the repository; a project-local seed file is one `git add -A` away from being committed
with the code it guards. The use-computer pattern of global-and-project does not carry over because
the thing stored is not a project credential but a person's identity.

## Names

A name is a TOML key, an environment variable fragment, and a word on the command line, so it is
constrained to what is unambiguous in all three: `^[A-Za-z0-9][A-Za-z0-9_-]*$`. The names of the
CLI's own commands are **refused** — an account named `list` would be unreachable through the
default command forever, and that is a trap set at enrollment time, not a runtime surprise.

## When it refuses

- **No account named 'x'** — the error tells the agent to ask the user to run `totp add x`, and
  never to ask for the seed in the conversation. It does not list the accounts that do exist: a
  menu reads as a list to try.
- **The stored value does not decrypt with the current key** — the key was lost or replaced, and
  the remedy is the same either way: re-add from the phone. The message says that instead of naming
  a cipher.
- **An account named like a command, or with characters a TOML key cannot carry** — refused at
  write time, with the rule in the message.
