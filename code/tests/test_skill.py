"""The skill: installation, ownership, and the claims being real.

A test asserts the skill's claims are real, not that it is complete: every command it mentions
must exist, and every flag it teaches must be offered by the command it is taught for. The
direction that matters is the harmful one -- a skill telling an agent to pass a removed flag
sends it into a usage error in the middle of a task. A missing command is merely thin, and
`--help` covers thin.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.conftest import CliResult, strip_ansi
from totp_cli import cli
from totp_cli.cli import _COMMANDS, EXIT_FAILURE, EXIT_OK, app
from totp_cli.skill import MARKER_KEY, MARKER_VALUE, Scope, bundled_text, status

SRC = Path(__file__).parent.parent / "src"
DIR = Path(__file__).parent


def invoke(runner: CliRunner, *args: str | Path) -> CliResult:
    return runner.invoke(app, [str(arg) for arg in args], catch_exceptions=False)


# --- bundled -----------------------------------------------------------------------------------


def test_the_skill_is_package_data_and_carries_its_marker() -> None:
    text = bundled_text()
    assert text.startswith("---\n")
    assert f"{MARKER_KEY}: {MARKER_VALUE}" in text.split("---")[1]
    assert "## Do this first" in text  # the executable part comes first


def test_the_bundled_copy_is_the_one_in_the_repository() -> None:
    # The file in src/ *is* the wheel content: force-include would silently ship a stale
    # copy if the two ever diverged, and this is the cheap check that they cannot.
    assert (SRC / "totp_cli" / "skill" / "SKILL.md").read_text(encoding="utf-8") == bundled_text()


# --- install / update / remove -----------------------------------------------------------------


def test_install_writes_the_bundled_skill(tmp_path: Path, runner: CliRunner) -> None:
    skills = tmp_path / "skills"
    result = invoke(runner, "skill", "install", "--dir", skills)
    assert result.exit_code == EXIT_OK
    target = skills / "totp" / "SKILL.md"
    assert target.read_text(encoding="utf-8") == bundled_text()
    state = status(Scope.AGENTS, override=skills)
    assert state.installed and state.owned and state.up_to_date


def test_status_reports_missing_then_up_to_date(tmp_path: Path, runner: CliRunner) -> None:
    skills = tmp_path / "skills"
    result = invoke(runner, "skill", "status", "--dir", skills)
    assert "missing" in result.stdout
    invoke(runner, "skill", "install", "--dir", skills)
    result = invoke(runner, "skill", "status", "--dir", skills)
    assert "up-to-date" in strip_ansi(result.stdout)


def test_install_refuses_to_overwrite_without_force(tmp_path: Path, runner: CliRunner) -> None:
    skills = tmp_path / "skills"
    invoke(runner, "skill", "install", "--dir", skills)
    result = invoke(runner, "skill", "install", "--dir", skills)
    assert result.exit_code == EXIT_FAILURE
    assert "Pass --force" in strip_ansi(result.stderr)
    assert invoke(runner, "skill", "install", "--dir", skills, "--force").exit_code == EXIT_OK


def test_nothing_foreign_is_ever_touched(tmp_path: Path, runner: CliRunner) -> None:
    skills = tmp_path / "skills"
    foreign = skills / "totp" / "SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("---\nname: somebody-elses\n---\ntheirs\n", encoding="utf-8")
    for verb in ("install", "update", "remove"):
        result = invoke(runner, "skill", verb, "--dir", skills)
        assert result.exit_code == EXIT_FAILURE
        assert "does not carry the x-skill-id: totp marker" in strip_ansi(result.stderr)
        assert "Refusing to" in strip_ansi(result.stderr)
    assert foreign.read_text(encoding="utf-8").startswith("---\nname: somebody-elses")


def test_update_refreshes_an_own_copy(tmp_path: Path, runner: CliRunner) -> None:
    skills = tmp_path / "skills"
    target = skills / "totp" / "SKILL.md"
    invoke(runner, "skill", "install", "--dir", skills)
    # Stale but still ours: the marker survives, the content does not match the bundle.
    target.write_text(
        "---\nx-skill-id: totp\nx-skill-version: \"0\"\n---\nan older instruction set\n",
        encoding="utf-8",
    )
    result = invoke(runner, "skill", "update", "--dir", skills)
    assert result.exit_code == EXIT_OK
    assert target.read_text(encoding="utf-8") == bundled_text()


def test_remove_deletes_the_file_and_the_empty_directory(tmp_path: Path, runner: CliRunner) -> None:
    skills = tmp_path / "skills"
    invoke(runner, "skill", "install", "--dir", skills)
    result = invoke(runner, "skill", "remove", "--dir", skills)
    assert result.exit_code == EXIT_OK
    assert not (skills / "totp").exists()
    assert invoke(runner, "skill", "remove", "--dir", skills).exit_code == EXIT_OK  # idempotent


def test_the_project_scope_defaults_to_the_neutral_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    monkeypatch.chdir(tmp_path)
    assert invoke(runner, "skill", "install", "--scope", "project").exit_code == EXIT_OK
    assert (tmp_path / ".agents" / "skills" / "totp" / "SKILL.md").is_file()


def test_the_project_scope_follows_an_existing_claude_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".claude" / "skills").mkdir(parents=True)
    invoke(runner, "skill", "install", "--scope", "project")
    assert (tmp_path / ".claude" / "skills" / "totp" / "SKILL.md").is_file()


def test_the_skill_json_envelope(tmp_path: Path, runner: CliRunner) -> None:
    import json

    skills = tmp_path / "skills"
    invoke(runner, "skill", "install", "--dir", skills)
    result = invoke(runner, "skill", "status", "--dir", skills, "--format", "json")
    payload = json.loads(result.stdout)
    assert payload["action"] == "status"
    assert payload["status"] == "up-to-date"
    assert payload["scope"] == "project"
    assert payload["path"].endswith("SKILL.md")


# --- the claims are real -----------------------------------------------------------------------


def test_every_command_the_skill_mentions_exists() -> None:
    # `totp code github`, `totp github`, `totp list` … -- the words after `totp` that are not
    # an account name must be commands the CLI actually has.
    text = bundled_text()
    mentioned = set(re.findall(r"`totp ([a-z][a-z-]*)", text))
    known = set(_COMMANDS) | {"github"}  # github is the example account name
    unknown = mentioned - known
    assert not unknown, f"the skill mentions commands that do not exist: {sorted(unknown)}"


#: The flags the skill actually teaches, with the command it teaches them for. A pair belongs
#: here only when the skill mentions the flag -- the test refuses a pair whose claim has
#: quietly vanished, which is the failure an agent would otherwise pay for mid-task.
TAUGHT = [
    (["code", "--help"], "--format"),
    (["list", "--help"], "--format"),
    (["skill", "install", "--help"], "--scope"),
]

#: Every flag this CLI offers, so a mention of something that no longer exists -- or never
#: did -- fails a test instead of an agent's task. `--secret` and `--text` belong to
#: use-computer, the paired tool: the composition line in the skill is a claim about that CLI,
#: and it cannot be verified from this package.
KNOWN_FLAGS = {
    "--format",
    "--scope",
    "--dir",
    "--force",
    "--min-validity",
    "--no-wait",
    "--at",
    "--issuer",
    "--digits",
    "--period",
    "--algorithm",
    "--help",
    "--version",
    "--secret",
    "--text",
}


def test_every_flag_the_skill_mentions_exists() -> None:
    mentioned = set(re.findall(r"--[a-z][a-z-]*", bundled_text()))
    unknown = mentioned - KNOWN_FLAGS
    assert not unknown, f"the skill mentions flags that do not exist: {sorted(unknown)}"


@pytest.mark.parametrize(("args", "flag"), TAUGHT)
def test_every_flag_the_skill_teaches_exists_on_the_command_taught(
    runner: CliRunner, args: list[str], flag: str
) -> None:
    assert flag in bundled_text(), f"the skill no longer teaches {flag}; update TAUGHT with it"
    result = runner.invoke(app, args, catch_exceptions=False)
    assert result.exit_code == EXIT_OK
    assert flag in result.stdout, f"{' '.join(args)} no longer offers {flag}"


def test_the_taught_composition_runs(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `use-computer type --text "$(totp code github)"` -- the substitution half of it is ours.
    # This runs the real console-script path, not the CliRunner, because the rewrite of argv
    # is the entry point's job and only the entry point can prove it.
    monkeypatch.setenv("TOTP_CLI_ACCOUNT_GITHUB", "JBSWY3DPEHPK3PXP")
    completed = subprocess.run(
        [sys.executable, "-m", "totp_cli.cli", "github"],
        capture_output=True,
        text=True,
        cwd=str(SRC),
    )
    assert completed.returncode == EXIT_OK
    assert re.fullmatch(r"[0-9]{6}", completed.stdout), completed.stdout


def test_the_cli_module_name_is_stable() -> None:
    # The subprocess above relies on `python -m totp_cli.cli`; the console script relies on
    # `totp_cli.cli:main`. One test, one place, both names.
    assert callable(cli.main)
