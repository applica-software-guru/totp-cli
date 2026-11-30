---
title: "Users"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Users

`totp` has one primary consumer that is not human, and two human ones.

### The calling AI agent (primary)

A computer-use agent in the middle of a two-factor login. It has already typed the password — often
with use-computer — and now the form wants a six-digit code. It invokes the CLI, reads stdout, and
never reads stderr except when something fails.

What it needs:

- **One line of stdout, and nothing else.** The digits, so `$(totp code github)` composes with the
  tool that types them; anything more would break the substitution and cost tokens.
- **A freshness guarantee, not a freshness report.** The agent cannot judge "4 seconds left" from
  one form to the next; the tool must hand over a code that is safe to type, or wait until one is.
- **Stable, non-negotiable exit codes.** 0 success, 1 failure, 2 bad usage. This is the signal to
  branch on.
- **A bundled skill** describing how to drive the tool, installable into the agent's own skills
  directory so the instructions ship with the installed version.
- **Nothing to decide that it cannot observe.** There is one store, on this machine, and no
  profiles. If the account is missing, the agent's job is to relay one command to the user — never
  to ask for the seed.
- **Error messages that end the conversation safely.** "No account named 'x'. Ask the user to run
  `totp add x`" is a complete instruction; a message that merely says "not found" invites the agent
  to improvise, and the improvisation is asking the user to paste the seed into chat.

**This agent is not always a frontier model.** It is increasingly a 27B running locally, and that
reader does not hold a long argument — it copies the nearest example and acts. The skill puts the
executable part first, and every command it shows is one the reader can run verbatim.

### The person at the machine (owner)

Whoever enrolled the accounts and exported them from the phone. The only user who ever touches a
seed.

What they need:

- **`add` and `import` that read the secret from stdin**, never from an argument: the value must
  not land in the shell history or in `ps`.
- **A verification moment.** `add` prints the current code next to the account it just stored, so
  it can be compared against the phone before anything depends on it.
- **`list` and `rm`** to see what is held, and to retire an account when a service is re-enrolled.
- **`skill install`**, once, into the agent's skills directory.
- Human-facing prompts and diagnostics on **stderr**, so stdout stays machine-clean even while a
  human is driving.

### The maintainer / CI

Whoever releases the package and keeps it working across the supported dependency range.

What they need:

- A CI matrix over both ends of the supported typer range, because typer's breaking changes are the
  reason this project pins the way it does.
- A release gated on the git tag matching the version in `pyproject.toml` and on the bundled
  `SKILL.md` being present in the built wheel.
- Tests that pass identically on a laptop and inside GitHub Actions — no ambient environment,
  no colour-dependent assertions — and a clock that is mocked, so no test ever waits thirty real
  seconds.

## Agent Notes

The agent is the user whose experience is designed for first. When a trade-off arises between human
ergonomics and machine legibility of the output, machine legibility wins. The one exception is the
seed: it is typed by the human, and the machine — agent and CLI alike — is built to never see it.
