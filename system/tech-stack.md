---
title: "Tech Stack"
status: synced
author: ""
last-modified: "2026-11-30T00:00:00.000Z"
version: "1.0"
---

# Tech Stack

Mirrors use-computer. Every pin below exists because of something that broke there.

## Distribution

Published to PyPI as **`totp-authenticator-cli`** — `totp-cli` and `totp` are both taken there by
unrelated projects. The console script stays `totp` and the import package stays `totp_cli`.
Anything that tells a user what to install names the distribution.

## Runtime

- **Python 3.10 or newer**, with **3.12** as the runtime.
- **uv** for dependencies and builds. `uv.lock` is **left uncommitted**, so CI resolves the way a
  user installing from PyPI does.
- **hatchling** as the build backend, with the skill force-included in the wheel.

## Core dependencies

| Package | Constraint | Why |
| --- | --- | --- |
| pydantic | 2.x | Every data model; result models frozen; `SecretStr` for the seed. |
| typer | **>= 0.16, never 0.12** | CLI. 0.12 lacks what this CLI relies on. |
| rich | >= 13 | Terminal output — **stderr only**, never JSON. |
| cryptography | >= 42 | Fernet, for the store. **Core, not an extra.** |
| tomli | **only below Python 3.11** | `tomllib` is stdlib from 3.11. |

`cryptography` is the one dependency that had to argue its way out of an extras list, and it makes
the same argument it made in use-computer: a store that is *sometimes* encrypted is not a property
anybody can plan around, and it ships wheels for every platform and Python this package supports,
so there is no build step to fail and nobody is left with a broken CLI.

**There are no optional extras.** use-computer has them because its backends and accessibility
bindings are platform choices; this tool is pure Python over the standard library — `hmac`,
`hashlib`, `struct`, `base64`, `urllib.parse`, `datetime` — plus the five packages above, on every
platform, identically. A QR decoder would have been the one extra (zbar needs a system library),
and that is precisely why the import path is paste, not camera.

## Development

- **pytest** for tests; the stdlib `monkeypatch` for the clock and the XDG directories — no
  `pytest-mock`, nothing here needs a mock library that `monkeypatch` does not already cover.
- **ruff** at line length 100, selecting `E, F, I, UP, B, SIM, C4`, with `B008` ignored in the
  `cli` module for the typer idiom of defaults-as-calls in signatures.
- **mypy** in strict mode over `src` and `tests`.

## Conventions carried over from use-computer

Each of these cost real debugging there, and none of them is negotiable here:

- **Never import a transitive dependency without declaring it** — an undeclared `click` import
  survived in use-computer until typer dropped click.
- **A dependency floor is a version actually tested in CI**, both ends of the typer range.
- **In tests, strip ANSI from CLI output and pin `TERM`, `COLUMNS`, `NO_COLOR`** — rich enables
  colour inside GitHub Actions and its highlighter splits tokens across styled spans, so substring
  assertions pass locally and fail on CI.
- **Isolate the test environment** from ambient `TOTP_CLI*`, `CLAUDE*` and `XDG*` variables and
  from any home above the checkout — every store-reading test would otherwise read the developer's
  real accounts, and a writing test would write into them.
- **JSON with plain `json.dumps`, never through rich**; rich soft-wraps and can emit a newline
  inside a JSON string.
- **The default command is argv rewriting in the entry point**, never a `TyperGroup` subclass —
  typer 0.27 stopped being click-based and that approach breaks silently.

## CI and release

`.github/workflows/` at the repository root (GitHub only reads them there), every step running in
`code/`:

- **ci.yml** — a matrix over `python 3.10 + typer==0.16.0` and `python 3.12 + typer` (and the
  floor on 3.12), running ruff, mypy and pytest on every push and pull request.
- **publish.yml** — on a published GitHub release, after the matrix re-runs: build the wheel,
  verify the bundled `SKILL.md` is in it and the tag matches the version in `pyproject.toml`, then
  upload to PyPI through Trusted Publishing rather than a long-lived token.
