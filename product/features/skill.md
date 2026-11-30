---
title: "Agent Skill"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Agent Skill

The calling agent needs instructions for driving `totp`, and those instructions must match the
installed version. So the skill ships **inside the package** and is installed from it.

## Where it lives

`code/src/totp_cli/skill/SKILL.md` — package data inside the package, **not** at the repository
root. A file at the repository root does not ship in the wheel, and a skill that is not in the
wheel does not exist for anyone who installed from PyPI. CI verifies its presence in the built
wheel before release.

## The commands

```
totp skill install  [--scope user|project|agents|claude] [--dir PATH] [--force]
totp skill update   [--scope …] [--dir PATH]
totp skill remove   [--scope …] [--dir PATH]
totp skill status   [--scope …] [--dir PATH]
```

`--scope project` follows the layout the target project already uses — `.claude/skills` when it is
there, `.agents/skills` when it is — and defaults to the neutral `.agents/skills` when neither
exists. `--scope user` does the same under the home directory. `--dir` overrides the location
outright.

Ownership is proven, not assumed: nothing here ever writes to or deletes a directory that does not
carry this skill's frontmatter marker (`x-skill-id: totp`). Removing a directory someone else owns
is unrecoverable, and the marker is the proof of ownership. `install` refuses to overwrite without
`--force`; `update` is exactly "install over our own copy".

## What it is for

`--help` lists the flags. What it cannot say is **what not to do**, and that is the skill's job:

- **Never run `add` or `import` yourself.** The seed is a permanent credential, and if the agent is
  holding the value it is already in its context — the store bought nothing. The same rule covers
  the export URI, which is every seed on the phone in one string.
- **Never ask the user for a seed or a code in the conversation.** When an account is missing, the
  tool's error already says the one sentence to relay: ask the user to run `totp add x`. A helpful
  agent that asks for the value instead is the exact outcome the design exists to prevent.
- **Call `code` immediately before typing.** The freshness guarantee is made at the moment of the
  call; a code read at the start of a task and typed a minute later is a rejection.
- **A rejected code is retried once, not ten times.** Expiry looks identical to a wrong seed, and
  the distinguishing move is a fresh code — not a louder retry, which is how rate limits and
  lockouts happen.
- **Compose, don't transcribe.** `use-computer type --text "$(totp code github)"` sends the digits
  from the store to the keystrokes without passing through the agent's context. A code is not a
  secret beyond its thirty seconds, so one appearing in a result line is acceptable — but never
  typing it into the conversation at all is still better.

Enumerating the surface would produce a second `--help`, longer than the first, that still would
not say when to stop retrying. So the skill names the commands and the rules that carry a
**judgement**, and points at `--help` for the rest.

## Two readers

A frontier model holds the whole argument at once and reasons by analogy from it. A 27B running
locally does not: it takes what is in front of it and acts, and when it has not followed the
argument it does not say so — it emits a plausible command with a wrong flag. So the skill puts
the executable example first, states each rule where it is needed and nowhere else, and carries no
example the reader cannot correctly generalise from.

## The claims are tested

A test asserts the skill's claims are real, not that it is complete: every command and flag it
mentions must exist, on the command it is claimed for. That is the direction that matters — a
skill telling an agent to pass a removed flag is actively harmful; one that omits a command is
merely thin, and `--help` covers thin.
