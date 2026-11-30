---
name: totp
description: Generates the two-factor TOTP codes an autonomous agent needs to finish a login — accounts imported once from Google Authenticator and stored encrypted, each code handed over with a guaranteed minimum of validity, so call it right before typing. Never run add or import yourself, and never ask the user for a seed or an export URI: the seed is a permanent credential and the error message already names the command to relay. Composes with use-computer — type --text "$(totp code NAME)" — so the digits go from the store to the keystrokes without passing through your context.
x-skill-id: totp
x-skill-version: "1"
---

# totp

You finish two-factor logins through the `totp` CLI. It holds the accounts — imported once from
the user's Google Authenticator — and hands you the code for the window you ask in. You read a
code; you never touch the seed, and no command exists that would show you one.

## Do this first

The form wants six digits. One call, one line of stdout, nothing else:

```bash
totp code github
```

That is the whole common case. `code` is also the default command, so `totp github` is the same
call. If you are driving the keyboard with use-computer, compose instead of transcribe:

```bash
use-computer type --text "$(totp code github)"
```

The digits go from the store to the keystrokes without passing through your context — the same
discipline as `--secret`, and it is free here, so it is the pattern to prefer. A code that does
pass through your context is a failure of elegance, not of security: a code is worth one login
and thirty seconds. Still, prefer the substitution.

Not sure which account name the form wants? List before you guess:

```bash
totp list
```

## What a code is worth

A code is valid for **one step — thirty seconds by default** and **one use**. The clock that
made it is the machine's, and the tool already refused to give you a code with under 5 seconds
left: it waits for the next step and says so on stderr. Two consequences, and only two:

- **Call it right before you type.** The guarantee is fresh at the moment of the call. A code
  fetched at the start of a task and typed a minute later is a dead code wearing a live one's
  clothes.
- **A wait of up to one step is normal.** The call may take thirty seconds; that is the tool
  declining to hand you something that expires under your fingers. Do not kill it, do not retry
  it, do not work around it.

## The contract

- **stdout is the code.** Digits, no trailing newline, nothing else — read it, type it, move on.
- **stderr** is diagnostics and errors: the wait line, warnings. Read it when something fails.
- **exit codes**: `0` success, `1` failure, `2` bad usage. This is the signal to branch on.
- `--format json` exists on `code` and `list` and costs about three times the tokens for
  nothing the text does not already say. The freshness is guaranteed, not reported.

`totp <command> --help` lists every flag. This document covers the ones that carry a judgement;
`--help` covers the rest.

## Where accounts come from

`totp list` shows every account: name, issuer, digits, period, algorithm. Names are exact — no
substring matching, so a typo fails loudly instead of resolving to a neighbour.

**Never run `add` or `import` yourself.** Both are the moment a seed passes through the
terminal, and if you are holding the value it is already in your context — the store bought
nothing. The export URI is worse: it is every seed on the phone in one string.

**Never ask the user for a seed, a code, or an export URI in this conversation.** When an
account is missing, the tool's error already says the one sentence to relay:

```
no account named 'github'. Ask the user to run `totp add github`. Do not ask them for the seed here.
```

Repeat that sentence to the user and stop. The user runs `totp add github` or pastes their
export into `totp import` themselves, and the seed never enters your context.

## When it refuses

- **`no account named …`** — nothing is stored under that name. Relay the error's sentence and
  stop. Do not try neighbouring names: you would be generating codes for the wrong service's
  login form.
- **`N accounts are stored; pass one by name`** — you omitted the name and several answer.
  `totp list`, pick, call again with the name.
- **`the stored seed … is not readable with the current key`** — the store's key was lost.
  The remedy is the user's: re-add from the phone. Relay it and stop.
- **`--min-validity must be below the account's period`** — you asked for a guarantee no code
  can satisfy. A code is never valid longer than one step.
- **Exit 1 from `import`, a line saying `refused …`** — the user's import was partial. It stored
  what it could; the line names the account and the reason. Report the summary, not a retry.

## A rejected code

The form says "invalid code". Two causes look identical from where you sit: the code expired on
the way in, or the stored seed is wrong. The order that tells them apart costs one retry:

1. **Call `totp code NAME` again and type the fresh one.** If the first was a timing problem,
   this is the fix.
2. **A second rejection is not a timing problem.** Stop retrying — the next thing past a wrong
   seed is a rate limit or a lockout, and every retry makes it more likely. Tell the user the
   account needs re-enrolling, and name the account.

Never retry a rejected code more than once, and never "generate a few codes and try them all":
each attempt is a login attempt as far as the server is concerned.

## The clock, when everything fails

The tool does not check the time against the network — it is a drop-in, and agent machines are
routinely offline. When the code you generate is simply *not the number the phone is showing*,
the seed is usually right and the clock is wrong. Prove it instead of guessing:

```bash
now=$(date +%s)
for d in -60 -30 0 30 60; do echo "$d: $(totp code NAME --at $((now + d)))"; done
```

If the phone's number appears at `-30` or `+30`, the parameters are right and this machine's
clock is off by that much: tell the user, and do not keep generating codes. If it appears
nowhere in the sweep, the stored seed or its parameters differ from the phone's, and the account
has to be added again — `totp add NAME` or `totp import`, by the user.

## Managing the skill itself

```bash
totp skill status    # is it installed, is it current
totp skill install   # into this project's skills directory (--scope user for the home)
totp skill update    # refresh after upgrading the package
```

The instructions you are reading ship inside the package, so they match the installed version.
If `status` says `outdated`, the package was upgraded since the skill was installed: run
`update` so what you read is what you run.
