"""Test environment isolation.

Two things bite in CI and not locally, and both are handled here:

* Ambient ``TOTP_CLI*``, ``CLAUDE*`` and ``XDG_*`` variables, and any home above the checkout,
  leak into resolution and change what a test resolves -- and a store-reading test would read
  the developer's real accounts, which is the one thing it must never be able to do.
* rich enables colour inside GitHub Actions, and its highlighter splits an option token across
  styled spans -- so substring assertions pass locally and fail on CI. ``TERM`` and ``COLUMNS``
  are pinned, and :func:`strip_ansi` removes what still gets through.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Protocol

import pytest
from typer.testing import CliRunner

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """Remove ANSI escapes, so an assertion means the same thing everywhere."""
    return _ANSI.sub("", text)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in list(os.environ):
        if name.startswith(("TOTP_CLI", "CLAUDE", "XDG_")):
            monkeypatch.delenv(name, raising=False)
    # Colour and width are what make CLI assertions environment-dependent.
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("NO_COLOR", "1")
    # An XDG home above the checkout is a store; point somewhere empty.
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True, exist_ok=True)
    (home / ".local" / "share").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    # Both mechanisms, because they are genuinely different: Path.home() consults HOME through
    # os.path.expanduser, but a patched Path.home does not reach expanduser() at all -- and
    # a path like "~" resolves through the latter.
    monkeypatch.setenv("HOME", str(home))
    # And USERPROFILE, because that is the variable expanduser reads on Windows.
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    # And the cwd, so no store is discovered above the checkout and nothing writes into one.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(elsewhere)


class CliResult(Protocol):
    """What a CliRunner result gives us.

    typer.testing re-exports click's Result without declaring it, so importing the name fails
    under mypy strict on the supported typer floor -- and importing it from click directly would
    mean depending on somebody else's transitive dependency. Structural typing needs neither.
    """

    exit_code: int

    @property
    def stdout(self) -> str: ...

    @property
    def stderr(self) -> str: ...


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """The path the global store takes under the isolated XDG home, for direct assertions."""
    return tmp_path / "home" / ".config" / "totp-cli" / "accounts.toml"
