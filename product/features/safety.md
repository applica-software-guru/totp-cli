---
title: "Safety"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Safety

One invariant holds the whole design together: **the seed never enters the agent's context.**
Everything below is either that rule or a consequence of it.

## The seed, the code, and what each is worth

| | The seed | A code |
| --- | --- | --- |
| Is | a permanent shared secret | six digits |
| Valid for | every future login, forever | one login, one 30-second step |
| Rotation | only by re-enrolling the service | happens by construction |
| Leaked once | the account is compromised | nothing is |
| Handling | encrypted at rest, stdin only, never printed | stdout is the point |

A password sits between the two: sensitive, but replaceable in minutes. The seed is not, and the
Google Authenticator export hands over **every account at once** — one pasted string that
permanently compromises every second factor on the phone. This is why the seed gets private-key
treatment, and why a code does not: printing a code is not a leak, it is the product. The design
spends its care where the asymmetry is.

## The rules

1. **The seed arrives on stdin, never as an argument.** An argument is visible in `ps` for the life
   of the process and in the shell history forever. `add` reads getpass at a terminal, piped bytes
   otherwise; `import` reads URIs the same way.
2. **The seed is encrypted at rest** — Fernet, key in the XDG data directory, ciphertext in the XDG
   config directory, both mode 0600 and private **at creation**. The separation is not against the
   local user; it is against a `~/.config` that gets synced, committed or pasted. See
   [account-store.md](account-store.md).
3. **Nothing ever prints a seed.** Not `list`, not an error, not a traceback: the value is a
   `SecretStr` from the moment it is decrypted, which masks it in a `repr` and a log line as well.
   Defence in depth, not the mechanism — the mechanism is that no code path that serialises ever
   holds the plaintext in a printable form.
4. **The TOML writer only ever sees ciphertext.** The store file is written from encrypted
   values; there is no code path that writes a plaintext seed to disk.
5. **The agent never runs `add` or `import`.** Both are the moment the seed passes through the
   terminal, and both are taught as human commands in the skill. The missing-account error points
   at them by name, so the agent's move is to relay one sentence, not to improvise.
6. **The code is never asked for in the conversation.** The composition
   `use-computer type --text "$(totp code github)"` sends the digits from the store to the
   keystrokes without the agent reading them. A code the agent *does* read is a failure of
   elegance, not of security — thirty seconds and one use — but the substitution is free, so it is
   the taught pattern.

## The environment layer is plaintext, and says so

`TOTP_CLI_ACCOUNT_<NAME>` supplies a seed in the environment for a headless machine. The
environment of a process is readable by that process and its children; pretending an env var is a
secret would be theatre. What it buys is a machine where the seed never touches disk, and the
documentation states the trade rather than hiding it.

## Files, modes, and the window chmod leaves open

Every file this tool writes — the store and the key — is created with `os.open` at mode 0600.
A file chmod'ed *after* creation is world-readable for the moment in between, and what is readable
in that window is either the seed or the key to it.

## Retry etiquette

The failure mode this tool can create but not observe is a rejected code: expiry and a wrong seed
read identically from the outside. The guidance — one retry with a fresh code, then stop and tell
the user, because the next thing past a wrong seed is a rate limit or a lockout — lives in the
skill, at the point of use. See [skill.md](skill.md).

## Non-goals

- **Not protecting against the local user.** A process running as the user can read the key and
  the store, and more simply can just run `totp code`. What is protected against is *leakage by
  copying* — synced configs, dotfiles repos, pasted bug reports — and the agent's own context.
- **Not protecting the machine the agent runs on from the agent.** The agent can call `code` for
  any account; that is the design, and the codes are the product. What it cannot do — by
  construction, not by policy — is extract a seed, because no command ever emits one.
