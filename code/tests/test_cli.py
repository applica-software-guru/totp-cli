"""The CLI contract: the code on stdout, diagnostics on stderr, the documented exit codes."""

from __future__ import annotations

import json
import stat
import sys
import time as real_time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.conftest import CliResult, strip_ansi
from totp_cli import cli
from totp_cli.accounts import Accounts
from totp_cli.cli import EXIT_FAILURE, EXIT_OK, EXIT_USAGE, app, apply_default_command
from totp_cli.otp import decode_seed, totp

SEED = "JBSWY3DPEHPK3PXP"
RAW = decode_seed(SEED)  # what the store decrypts and the HMAC actually consumes


class FakeClock:
    """A clock that only moves when told to, and records every sleep.

    No test should ever wait thirty real seconds to check a boundary, so the one place time
    becomes observable takes its clock as a parameter -- and this is what it gets.
    """

    def __init__(self, now: float) -> None:
        self.now = now
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock(1_000_020.0)  # a step boundary: the full 30s ahead
    monkeypatch.setattr(cli, "time", fake)
    return fake


def invoke(runner: CliRunner, *args: str, input: str | None = None) -> CliResult:
    return runner.invoke(app, list(args), catch_exceptions=False, input=input)


def add_account(runner: CliRunner, name: str = "github", seed: str = SEED) -> CliResult:
    return invoke(runner, "add", name, "--issuer", "GitHub", input=seed + "\n")


def code_at(clock: FakeClock, seed: str = SEED) -> str:
    return totp(decode_seed(seed), at=clock.time())


# --- code --------------------------------------------------------------------------------------


def test_code_writes_the_digits_and_nothing_else(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    result = invoke(runner, "code", "github")
    assert result.exit_code == EXIT_OK
    assert result.stdout == code_at(clock)
    assert len(result.stdout) == 6  # digits, no trailing newline, nothing else


def test_code_omitting_the_name_uses_the_only_account(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    assert invoke(runner, "code").stdout == code_at(clock)


def test_code_with_no_account_names_the_remedy(runner: CliRunner) -> None:
    result = invoke(runner, "code", "github")
    assert result.exit_code == EXIT_FAILURE
    assert result.stdout.strip() == ""
    assert "Ask the user to run `totp add github`" in strip_ansi(result.stderr)


def test_the_freshness_guarantee_waits_one_step(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 2 seconds left in the step: under the 5s floor, so the tool must hand over the *next*
    # step's code instead, having crossed the boundary once.
    clock = FakeClock(1_000_048.0)
    monkeypatch.setattr(cli, "time", clock)
    add_account(runner)
    result = invoke(runner, "code", "github")
    assert result.exit_code == EXIT_OK
    assert result.stdout == code_at(clock)  # the code of the step *after* the sleep
    assert len(clock.slept) == 1
    assert "waited" in strip_ansi(result.stderr)


def test_no_wait_takes_whatever_is_left(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock(1_000_048.0)
    monkeypatch.setattr(cli, "time", clock)
    add_account(runner)
    result = invoke(runner, "code", "github", "--no-wait")
    assert result.stdout == code_at(clock)
    assert clock.slept == []


def test_a_higher_floor_is_honoured(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock(1_000_032.0)  # 18s left: fine at 5, too little at 20
    monkeypatch.setattr(cli, "time", clock)
    add_account(runner)
    result = invoke(runner, "code", "github", "--min-validity", "20")
    assert result.stdout == code_at(clock)
    assert clock.slept == [pytest.approx(18.05)]


def test_a_floor_at_or_above_the_period_is_a_usage_error(
    runner: CliRunner, clock: FakeClock
) -> None:
    add_account(runner)
    for value in ("30", "31"):
        result = invoke(runner, "code", "github", "--min-validity", value)
        assert result.exit_code == EXIT_USAGE
        assert "below the account's 30s period" in strip_ansi(result.stderr)


def test_a_negative_floor_is_a_usage_error(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    assert invoke(runner, "code", "github", "--min-validity", "-1").exit_code == EXIT_USAGE


def test_the_json_envelope(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    result = invoke(runner, "code", "github", "--format", "json")
    payload = json.loads(result.stdout)
    assert payload["account"] == "github"
    assert payload["code"] == code_at(clock)
    assert payload["valid-seconds"] == 30.0
    assert payload["period"] == 30
    assert payload["digits"] == 6
    assert payload["algorithm"] == "sha1"
    assert payload["generated-at"].endswith("Z")


def test_the_environment_layer_answers(
    runner: CliRunner, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TOTP_CLI_ACCOUNT_PRODUCTION", SEED)
    result = invoke(runner, "code", "production")
    assert result.stdout == code_at(clock)


# --- add ---------------------------------------------------------------------------------------


def test_add_stores_and_prints_the_verification_code(runner: CliRunner, clock: FakeClock) -> None:
    result = add_account(runner)
    assert result.exit_code == EXIT_OK
    assert result.stdout.startswith("stored github: 6 digits, 30s, sha1")
    assert f"current code {code_at(clock)}" in result.stdout
    assert "check it against your app" in result.stdout
    stored = Accounts().resolve("github")
    assert stored.seed.get_secret_value() == SEED
    assert stored.issuer == "GitHub"


def test_add_reads_the_seed_from_stdin_not_an_argument(runner: CliRunner, clock: FakeClock) -> None:
    # There is no --seed flag to pass, and the usage error for an empty one says why.
    result = invoke(runner, "add", "github", input="")
    assert result.exit_code == EXIT_USAGE
    assert "no seed given" in strip_ansi(result.stderr)


def test_add_replaces_a_stored_seed(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner, "github", SEED)
    add_account(runner, "github", "GEZDGNBVGY3TQOJQ")
    assert Accounts().resolve("github").seed.get_secret_value() == "GEZDGNBVGY3TQOJQ"


def test_add_refuses_an_unusable_seed_as_bad_usage(runner: CliRunner, clock: FakeClock) -> None:
    result = invoke(runner, "add", "github", input="TOOSHORT\n")
    assert result.exit_code == EXIT_USAGE
    assert "80-bit" in strip_ansi(result.stderr)


def test_add_refuses_a_command_name(runner: CliRunner, clock: FakeClock) -> None:
    result = invoke(runner, "add", "list", input=SEED + "\n")
    assert result.exit_code == EXIT_USAGE
    assert "could never be reached" in strip_ansi(result.stderr)


def test_add_accepts_the_parameters(runner: CliRunner, clock: FakeClock) -> None:
    result = invoke(
        runner,
        "add",
        "bank",
        "--digits",
        "8",
        "--period",
        "60",
        "--algorithm",
        "sha256",
        input=SEED + "\n",
    )
    assert result.exit_code == EXIT_OK
    assert "8 digits, 60s, sha256" in result.stdout
    stored = Accounts().resolve("bank")
    assert (stored.digits, stored.period, stored.algorithm) == (8, 60, "sha256")


def test_add_refuses_an_impossible_period(runner: CliRunner, clock: FakeClock) -> None:
    assert invoke(runner, "add", "x", "--period", "0", input=SEED).exit_code == EXIT_USAGE


# --- import ------------------------------------------------------------------------------------


def migration_payload() -> bytes:
    from tests.test_migration import account, payload

    return payload(
        account("alice", "Example"),
        account("Mario Rossi", "GitHub"),
    )


def test_import_reads_otpauth_uris_from_stdin(runner: CliRunner, clock: FakeClock) -> None:
    uri = "otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP&issuer=Example"
    result = invoke(runner, "import", input=f"{uri}\n")
    assert result.exit_code == EXIT_OK
    assert "imported alice (Example: alice)" in result.stdout
    assert "1 imported, 0 skipped, 0 refused" in result.stdout
    stored = Accounts().resolve("alice")
    assert stored.issuer == "Example"


def test_import_slugs_the_label_name(runner: CliRunner, clock: FakeClock) -> None:
    uri = "otpauth://totp/GitHub:mario%40example.com?secret=JBSWY3DPEHPK3PXP"
    result = invoke(runner, "import", input=uri + "\n")
    assert "imported mario-example-com (GitHub: mario@example.com)" in result.stdout
    assert Accounts().resolve("mario-example-com").name == "mario-example-com"


def test_import_reads_the_google_authenticator_export(runner: CliRunner, clock: FakeClock) -> None:
    import base64

    uri = (
        "otpauth-migration://offline?data="
        + base64.b64encode(migration_payload()).decode("ascii")
    )
    result = invoke(runner, "import", input=uri + "\n")
    assert result.exit_code == EXIT_OK
    assert "2 accounts in the export" in strip_ansi(result.stderr)
    assert "imported alice (Example: alice)" in result.stdout
    assert "imported mario-rossi (GitHub: Mario Rossi)" in result.stdout


def test_import_skips_hotp_accounts_with_the_reason(runner: CliRunner, clock: FakeClock) -> None:
    from tests.test_migration import (
        KEY,
        account,
        account_bytes,
        bytes_field,
        int_field,
        payload,
        text_field,
    )

    # Schema order: 1 secret, 2 name, 6 type (1 = HOTP), 7 counter.
    hotp = account_bytes(
        bytes_field(1, KEY),
        text_field(2, "bank"),
        int_field(6, 1),
        int_field(7, 41),
    )
    import base64

    uri = (
        "otpauth-migration://offline?data="
        + base64.b64encode(payload(hotp, account("alice", "Example"))).decode("ascii")
    )
    result = invoke(runner, "import", input=uri + "\n")
    assert result.exit_code == EXIT_OK  # skipped is a policy, not a failure
    assert "skipped bank (HOTP: a shared counter desyncs" in result.stdout
    assert "1 imported, 1 skipped, 0 refused" in result.stdout


def test_import_refuses_a_duplicate_without_force(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner, "alice", SEED)
    uri = "otpauth://totp/Example:alice?secret=GEZDGNBVGY3TQOJQ"
    result = invoke(runner, "import", input=uri + "\n")
    assert result.exit_code == EXIT_FAILURE  # a partial import succeeded, and says so
    assert "refused alice (already stored; pass --force to replace it)" in result.stdout
    assert "0 imported, 0 skipped, 1 refused" in result.stdout
    assert Accounts().resolve("alice").seed.get_secret_value() == SEED  # untouched


def test_import_force_replaces(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner, "alice", SEED)
    uri = "otpauth://totp/Example:alice?secret=GEZDGNBVGY3TQOJQ"
    result = invoke(runner, "import", "--force", input=uri + "\n")
    assert result.exit_code == EXIT_OK
    assert Accounts().resolve("alice").seed.get_secret_value() == "GEZDGNBVGY3TQOJQ"


def test_import_refuses_lines_that_are_not_uris(runner: CliRunner, clock: FakeClock) -> None:
    result = invoke(runner, "import", input="hello world\n# a comment\n\n")
    assert result.exit_code == EXIT_FAILURE
    assert "not an otpauth or otpauth-migration URI" in result.stdout


def test_import_skips_comments_and_blank_lines(runner: CliRunner, clock: FakeClock) -> None:
    uri = "otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP"
    result = invoke(runner, "import", input=f"# the phone's export\n\n{uri}\n")
    assert result.exit_code == EXIT_OK
    assert "1 imported" in result.stdout


# --- list / rm ---------------------------------------------------------------------------------


def test_list_is_columns_and_never_a_seed(runner: CliRunner, clock: FakeClock) -> None:
    assert invoke(runner, "list").stdout.strip() == "no accounts stored"
    add_account(runner)
    add_account(runner, "bank")
    result = invoke(runner, "list")
    lines = result.stdout.splitlines()
    assert lines[0].split()[:2] == ["name", "issuer"]
    assert any(line.startswith("github  GitHub") for line in lines)
    assert SEED not in result.stdout


def test_list_json(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    payload = json.loads(invoke(runner, "list", "--format", "json").stdout)
    row = payload["accounts"][0]
    assert row["name"] == "github"
    assert row["store"] == "global"
    assert row["added-at"].endswith("Z")


def test_rm_says_what_left_and_where(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    result = invoke(runner, "rm", "github")
    assert result.exit_code == EXIT_OK
    assert result.stdout.startswith("removed github from ")
    assert "accounts.toml" in result.stdout
    assert invoke(runner, "code", "github").exit_code == EXIT_FAILURE


def test_rm_of_a_missing_account_exits_one(runner: CliRunner, clock: FakeClock) -> None:
    result = invoke(runner, "rm", "github")
    assert result.exit_code == EXIT_FAILURE
    assert "no account named github" in strip_ansi(result.stderr)


# --- the store's hygiene through the CLI -------------------------------------------------------


def test_the_cli_never_writes_a_plaintext_seed(
    runner: CliRunner, clock: FakeClock, store: Path
) -> None:
    add_account(runner)
    text = store.read_text(encoding="utf-8")
    assert SEED not in text
    assert "gAAAA" in text
    assert stat.S_IMODE(store.stat().st_mode) == 0o600


# --- the default command ------------------------------------------------------------------------


def test_a_bare_word_becomes_the_code_command() -> None:
    assert apply_default_command(["totp", "github"]) == ["totp", "code", "github"]
    assert apply_default_command(["totp", "github", "--format", "json"]) == [
        "totp",
        "code",
        "github",
        "--format",
        "json",
    ]


def test_a_known_command_is_left_alone() -> None:
    for word in ("code", "add", "import", "list", "rm", "skill", "help", "version"):
        assert apply_default_command(["totp", word, "x"]) == ["totp", word, "x"]


def test_a_flag_is_left_alone() -> None:
    assert apply_default_command(["totp", "--help"]) == ["totp", "--help"]
    assert apply_default_command(["totp", "--version"]) == ["totp", "--version"]
    assert apply_default_command(["totp"]) == ["totp"]


def test_a_mistyped_command_answers_as_an_account_name() -> None:
    # `lsit` becomes `code lsit`, which answers "no account named 'lsit'" -- the documented
    # trade, symmetric with the store refusing command-like account names: a bare word can
    # only ever mean one thing, and the thing it means is an account.
    assert apply_default_command(["totp", "lsit"]) == ["totp", "code", "lsit"]


def test_main_rewrites_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(cli, "app", lambda: seen.append(list(sys.argv)))
    monkeypatch.setattr("sys.argv", ["totp", "github", "--format", "json"])
    cli.main()
    assert seen == [["totp", "code", "github", "--format", "json"]]


# --- version / usage ---------------------------------------------------------------------------


def test_version_is_text(runner: CliRunner) -> None:
    result = invoke(runner, "--version")
    assert result.exit_code == EXIT_OK
    assert result.stdout.startswith("totp ")
    assert result.stdout.endswith("\n")  # a normal line, like every other command


def test_bad_usage_exits_two(runner: CliRunner, clock: FakeClock) -> None:
    assert invoke(runner, "code", "github", "--format", "xml").exit_code == EXIT_USAGE
    assert invoke(runner, "add", "x", "--digits", "7", input=SEED).exit_code == EXIT_USAGE
    assert invoke(runner, "nonsense-flag").exit_code == EXIT_USAGE


def test_help_lists_the_commands(runner: CliRunner) -> None:
    result = invoke(runner, "--help")
    for command in ("code", "add", "import", "list", "rm", "skill"):
        assert command in result.stdout


# --- a real clock, once ------------------------------------------------------------------------


def test_the_real_clock_agrees_with_the_fake_one(runner: CliRunner) -> None:
    # One test against the machine's own clock: the code was generated at some moment between
    # two reads, and totp is constant within a step, so the answer is one of the two ends.
    add_account(runner)
    seed = RAW
    before = real_time.time()
    result = invoke(runner, "code", "github")
    after = real_time.time()
    assert result.stdout in {totp(seed, at=before), totp(seed, at=after)}


# --- --at: proving a clock disagreement --------------------------------------------------------


def test_at_generates_for_an_explicit_moment(runner: CliRunner, clock: FakeClock) -> None:
    add_account(runner)
    moment = 1_000_050.0  # one step after the fixture's boundary, not `now`
    result = invoke(runner, "code", "github", "--at", str(moment))
    assert result.stdout == totp(RAW, at=moment)
    assert result.stdout != code_at(clock)


def test_at_skips_the_freshness_wait(runner: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    # A caller comparing against a phone wants the code for that moment, not a sleep that hides
    # the skew it is trying to measure.
    clock = FakeClock(1_000_048.0)  # 2s left: under the floor, but --at means "this moment"
    monkeypatch.setattr(cli, "time", clock)
    add_account(runner)
    result = invoke(runner, "code", "github", "--at", "1000048")
    assert result.stdout == totp(RAW, at=1_000_048.0)
    assert clock.slept == []
    assert "waited" not in strip_ansi(result.stderr)


def test_the_sweep_finds_the_neighbouring_step(runner: CliRunner, clock: FakeClock) -> None:
    # The documented diagnostic: if the phone's code appears at -30 or +30, the seed is right and
    # the clock is off by that much.
    add_account(runner)
    now = int(clock.time())
    codes = [invoke(runner, "code", "github", "--at", str(now + d)).stdout for d in (-30, 0, 30)]
    assert codes[1] == code_at(clock)
    assert len(set(codes)) == 3
    assert codes[0] == totp(RAW, at=now - 30)
