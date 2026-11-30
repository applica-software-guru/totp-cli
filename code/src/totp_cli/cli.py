"""The command line the calling agent actually uses.

Three constraints here are not style choices:

* The default command is implemented by rewriting ``argv`` in the console-script entry point.
  It is never implemented by subclassing ``TyperGroup``: typer 0.27 stopped being click-based
  and that approach breaks silently.
* JSON is printed with plain ``json.dumps``. rich soft-wraps long strings and can emit a
  newline inside a JSON string, which corrupts the output an agent parses. rich is used only
  for human-facing text, and only on stderr.
* ``code`` writes its output with ``sys.stdout.write`` and no trailing newline, the way
  use-computer's ``secret get`` does: a pipe receives the exact bytes, and
  ``$(totp code NAME)`` drops straight into another command's argument.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from enum import Enum
from getpass import getpass
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from rich.console import Console
from rich.markup import escape

from totp_cli import render
from totp_cli.accounts import Account, Accounts, check_name, slug
from totp_cli.errors import SeedError, TotpError
from totp_cli.migration import decode as decode_migration
from totp_cli.otp import DEFAULT_PERIOD, decode_seed, seconds_remaining, totp
from totp_cli.skill import Scope
from totp_cli.skill import install as skill_install
from totp_cli.skill import remove as skill_remove
from totp_cli.skill import status as skill_status
from totp_cli.skill import update as skill_update
from totp_cli.uris import ParsedAccount, parse_migration_uri, parse_otpauth

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

#: The seconds a code must still have ahead of it before `code` will hand it over. Five is
#: enough to type six digits and submit; less than that and the form is racing the clock.
DEFAULT_MIN_VALIDITY = 5.0

#: Every name argv may start with. Anything else is an account name, and `code` is inserted.
_COMMANDS = frozenset({"code", "add", "import", "list", "rm", "skill", "help", "version"})


class OutputFormat(str, Enum):
    TEXT = "text"
    JSON = "json"


class DigitCount(str, Enum):
    """The two digit counts RFC 6238 leaves open, as every TOTP tool spells them."""

    SIX = "6"
    EIGHT = "8"

    @property
    def as_int(self) -> int:
        return 6 if self is DigitCount.SIX else 8


class Algorithm(str, Enum):
    SHA1 = "sha1"
    SHA256 = "sha256"
    SHA512 = "sha512"


app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Generate the TOTP codes an agent needs: accounts stored encrypted, each code handed "
    "over with the seconds it has left.",
)
skill_app = typer.Typer(no_args_is_help=True, help="Manage the bundled agent skill.")
app.add_typer(skill_app, name="skill")

_err = Console(stderr=True, highlight=False, soft_wrap=True)


def _version_callback(value: bool) -> None:
    if value:
        from totp_cli import __version__

        # Text, like everything else. A contract is worth what its least consistent command is
        # worth, and `--version` answering in JSON was the cheapest possible way to break it.
        _write(f"totp {__version__}")
        raise typer.Exit(EXIT_OK)


@app.callback()
def _main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version_callback, is_eager=True, help="Print the version."
        ),
    ] = False,
) -> None:
    """Generate the TOTP codes an agent needs, from accounts stored encrypted."""


# --- shared options ----------------------------------------------------------------------------

FormatOption = Annotated[
    OutputFormat,
    typer.Option("--format", help="The answer (default), or the JSON envelope for a parser."),
]

#: How long to wait for a fresh step, in the one place time becomes observable.
MinValidityOption = Annotated[
    float,
    typer.Option(
        "--min-validity",
        help="Seconds the code must still have; fewer than this and the tool waits for the "
        "next step.",
    ),
]

AtOption = Annotated[
    float | None,
    typer.Option(
        "--at",
        help="Generate for this Unix moment instead of now (skips the freshness wait). Use it "
        "to check whether a phone and this machine disagree about the time.",
        metavar="EPOCH",
    ),
]

NoWaitOption = Annotated[
    bool,
    typer.Option(
        "--no-wait", help="Take the current step's code, however little of it is left."
    ),
]

IssuerOption = Annotated[
    str | None, typer.Option("--issuer", help="The service, kept as metadata.")
]
DigitsOption = Annotated[
    DigitCount, typer.Option("--digits", help="Digits in the code.")
]
PeriodOption = Annotated[int, typer.Option("--period", help="Seconds per step.")]
AlgorithmOption = Annotated[Algorithm, typer.Option("--algorithm", help="The HMAC digest.")]
ForceOption = Annotated[bool, typer.Option("--force", help="Replace instead of refusing.")]
ScopeOption = Annotated[Scope, typer.Option("--scope", help="Where to install the skill.")]
DirOption = Annotated[
    Path | None, typer.Option("--dir", help="Skills directory, overriding the scope.")
]


# --- output ------------------------------------------------------------------------------------


def _write(text: str) -> None:
    print(text)


def _emit(payload: Any) -> None:
    # plain json.dumps, never rich: it soft-wraps long strings and can emit a newline inside
    # one, which corrupts the output an agent parses.
    print(json.dumps(payload))


def _say(template: str, **values: Any) -> None:
    _err.print(template.format(**values))


def _fail(exc: BaseException) -> NoReturn:
    _err.print(f"[red]error:[/red] {escape(str(exc))}")
    raise typer.Exit(EXIT_FAILURE)


def _usage(message: str) -> NoReturn:
    """A usage error: the caller typed something this CLI cannot mean, and exits 2."""
    _err.print(f"[red]error:[/red] {escape(message)}")
    raise typer.Exit(EXIT_USAGE)


# --- the clock ---------------------------------------------------------------------------------


def _await_fresh(min_validity: float, period: int) -> tuple[float, float]:
    """The moment to generate at, and how long was spent waiting for a fresh step.

    At most one step, once: after one sleep the code has a whole step ahead of it, and a clock
    that has drifted further than that is not a problem a sleep can fix -- the skill handles
    that one, by telling the user to check the clock.
    """
    at = time.time()
    remaining = seconds_remaining(at, period)
    if remaining >= min_validity:
        return at, 0.0
    waited = remaining + 0.05  # cross the boundary, not land on it
    time.sleep(waited)
    return time.time(), waited


def _moment(min_validity: float, period: int, at: float | None) -> tuple[float, float]:
    """Which moment to generate for: the one asked for, or now with the freshness guarantee.

    ``--at`` skips the wait on purpose. An explicit moment is a caller comparing this machine
    against a phone, and sleeping through a boundary would answer a question nobody asked --
    worse, it would hide the very skew it was invoked to measure.
    """
    if at is not None:
        return at, 0.0
    return _await_fresh(min_validity, period)


# --- code --------------------------------------------------------------------------------------


@app.command()
def code(
    name: Annotated[
        str | None,
        typer.Argument(help="The account to generate for. Omitted: the only stored account."),
    ] = None,
    min_validity: MinValidityOption = DEFAULT_MIN_VALIDITY,
    no_wait: NoWaitOption = False,
    at: AtOption = None,
    format: FormatOption = OutputFormat.TEXT,
) -> None:
    """The code for an account, with a guaranteed minimum of the step still ahead of it.

    stdout is the digits, nothing else, no trailing newline -- a pipe receives the exact bytes,
    and $(totp code NAME) drops straight into the command that types them.
    """
    if no_wait:
        min_validity = 0.0
    if min_validity < 0:
        _usage("--min-validity cannot be negative")
    accounts = Accounts()
    try:
        stored = accounts.resolve(name) if name is not None else accounts.only()
    except TotpError as exc:
        _fail(exc)
    if min_validity >= stored.period:
        _usage(
            f"--min-validity must be below the account's {stored.period}s period; no code is "
            "ever valid that long"
        )
    try:
        seed = decode_seed(stored.seed.get_secret_value())
    except SeedError as exc:
        # A stored seed that does not decode is a store problem, not a typing mistake: the
        # account was enrolled wrong or the store is corrupt, and retrying the same call
        # cannot change either.
        _fail(exc)
    at, waited = _moment(min_validity, stored.period, at)
    if waited:
        _say("waited {waited:.1f}s for a fresh code", waited=waited)
    value = totp(
        seed, at=at, period=stored.period, digits=stored.digits, algorithm=stored.algorithm
    )
    if format is OutputFormat.JSON:
        _emit(
            {
                "account": stored.name,
                "issuer": stored.issuer,
                "code": value,
                "valid-seconds": round(seconds_remaining(at, stored.period), 1),
                "period": stored.period,
                "digits": stored.digits,
                "algorithm": stored.algorithm,
                "generated-at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
        return
    sys.stdout.write(value)
    sys.stdout.flush()


# --- add ---------------------------------------------------------------------------------------


def _stdin_is_a_tty() -> bool:
    return sys.stdin.isatty()


def _read_stdin() -> str:
    return sys.stdin.read()


@app.command()
def add(
    name: Annotated[str, typer.Argument(help="The name commands will refer to.")],
    issuer: IssuerOption = None,
    digits: DigitsOption = DigitCount.SIX,
    period: PeriodOption = DEFAULT_PERIOD,
    algorithm: AlgorithmOption = Algorithm.SHA1,
) -> None:
    """Store an account, reading the seed from stdin. Never pass the seed as an argument.

    An argument is visible in `ps` for the life of the process and written to the shell history
    verbatim -- the same reason there is no --seed flag.
    """
    if not 1 <= period <= 3600:
        _usage("--period must be between 1 and 3600 seconds")
    try:
        check_name(name)
    except TotpError as exc:
        _usage(str(exc))
    seed = (
        getpass("Seed (base32): ", stream=sys.stderr)
        if _stdin_is_a_tty()
        else _read_stdin()
    ).strip()
    if not seed:
        _usage("no seed given; an account cannot be stored without one")
    try:
        raw = decode_seed(seed)
        account = Account(
            name=name,
            issuer=issuer,
            digits=digits.as_int,
            period=period,
            algorithm=algorithm.value,
            added_at=datetime.now(timezone.utc),
        )
        Accounts().put(account, seed)
    except SeedError as exc:
        _usage(str(exc))
    except TotpError as exc:
        _fail(exc)
    # The verification moment: the person adding this has the phone open right now, and
    # comparing the two is the only check the whole enrollment has.
    at = time.time()
    value = totp(raw, at=at, period=period, digits=digits.as_int, algorithm=algorithm.value)
    _write(
        f"stored {name}: {digits.as_int} digits, {period}s, {algorithm.value} — "
        f"current code {value}, valid {seconds_remaining(at, period):.0f}s; "
        "check it against your app"
    )


# --- import ------------------------------------------------------------------------------------


@app.command("import")
def import_accounts(
    force: ForceOption = False,
) -> None:
    """Read otpauth:// and otpauth-migration:// URIs from stdin, one per line.

    The migration URI is the Google Authenticator export: every account on the phone in one
    paste. HOTP accounts are skipped -- a shared counter desyncs from the phone the moment it
    is used -- and same-name accounts are refused unless --force is given.
    """
    counts = {"imported": 0, "skipped": 0, "refused": 0}
    accounts = Accounts()
    for line in _read_lines():
        _import_line(line, accounts, force, counts)
    summary = (
        f"{counts['imported']} imported, "
        f"{counts['skipped']} skipped, "
        f"{counts['refused']} refused"
    )
    _write(summary)
    if counts["refused"]:
        raise typer.Exit(EXIT_FAILURE)


def _read_lines() -> list[str]:
    if _stdin_is_a_tty():
        _say(
            "Paste otpauth:// or otpauth-migration:// URIs, one per line "
            "(# starts a comment); an empty line finishes:"
        )
        lines: list[str] = []
        while True:
            try:
                line = input()
            except EOFError:
                break
            if not line.strip():
                break
            lines.append(line)
        return lines
    return _read_stdin().splitlines()


def _import_line(raw: str, accounts: Accounts, force: bool, counts: dict[str, int]) -> None:
    line = raw.strip()
    if not line or line.startswith("#"):
        return
    lowered = line.lower()
    try:
        if lowered.startswith("otpauth-migration://"):
            payload = decode_migration(parse_migration_uri(line))
            _say("{count} accounts in the export", count=len(payload.accounts))
            for account in payload.accounts:
                _write(_store_one(account, accounts, force, counts))
            for error in payload.errors:
                counts["refused"] += 1
                _write(f"refused (from the export) {error}")
        elif lowered.startswith("otpauth://"):
            _write(_store_one(parse_otpauth(line), accounts, force, counts))
        else:
            counts["refused"] += 1
            _write(f"refused {line[:48]!r} (not an otpauth or otpauth-migration URI)")
    except (TotpError, ValueError) as exc:
        counts["refused"] += 1
        _write(f"refused {line[:48]!r} ({exc})")


def _store_one(
    parsed: ParsedAccount, accounts: Accounts, force: bool, counts: dict[str, int]
) -> str:
    """One URI account into the store, and the line that reports what happened to it."""
    if parsed.kind == "hotp":
        counts["skipped"] += 1
        label = parsed.name or parsed.issuer or "<unnamed>"
        return f"skipped {label} (HOTP: a shared counter desyncs from the phone that exported it)"
    name = slug(parsed.name or "") or slug(parsed.issuer or "")
    if not name:
        counts["refused"] += 1
        return (
            f"refused {parsed.name or parsed.issuer!r} (no usable name in the label; "
            "store it by hand with `totp add`)"
        )
    try:
        check_name(name)
    except TotpError as exc:
        counts["refused"] += 1
        return f"refused {name} ({exc})"
    if not force and any(entry.name == name for entry in accounts.entries()):
        counts["refused"] += 1
        return f"refused {name} (already stored; pass --force to replace it)"
    try:
        accounts.put(
            Account(
                name=name,
                issuer=parsed.issuer,
                digits=parsed.digits,
                period=parsed.period,
                algorithm=parsed.algorithm,
                added_at=datetime.now(timezone.utc),
            ),
            parsed.secret.get_secret_value(),
        )
    except TotpError as exc:
        counts["refused"] += 1
        return f"refused {name} ({exc})"
    counts["imported"] += 1
    display = parsed.name or name
    if parsed.issuer:
        return f"imported {name} ({parsed.issuer}: {display})"
    return f"imported {name} ({display})"


# --- list / rm ---------------------------------------------------------------------------------


@app.command("list")
def list_accounts(
    format: FormatOption = OutputFormat.TEXT,
) -> None:
    """List stored accounts. Never a seed."""
    entries = Accounts().entries()
    if format is OutputFormat.JSON:
        _emit(
            {
                "accounts": [
                    {
                        "name": entry.name,
                        "issuer": entry.issuer,
                        "digits": entry.digits,
                        "period": entry.period,
                        "algorithm": entry.algorithm,
                        "added-at": entry.added_at.strftime("%Y-%m-%dT%H:%M:%SZ")
                        if entry.added_at
                        else None,
                        "store": entry.store,
                    }
                    for entry in entries
                ]
            }
        )
        return
    _write(render.accounts(entries))


@app.command()
def rm(
    name: Annotated[str, typer.Argument(help="The account to remove.")],
) -> None:
    """Remove a stored account. The phone still holds it; re-adding is one command."""
    accounts = Accounts()
    try:
        removed = accounts.remove(name)
    except TotpError as exc:
        _fail(exc)
    if not removed:
        _say(
            "[red]error:[/red] no account named {name} in {path}",
            name=name,
            path=accounts.path,
        )
        raise typer.Exit(EXIT_FAILURE)
    _write(f"removed {name} from {accounts.path}")


# --- skill -------------------------------------------------------------------------------------


@skill_app.command("install")
def skill_install_command(
    scope: ScopeOption = Scope.PROJECT,
    dir: DirOption = None,
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing copy.")] = False,
    format: FormatOption = OutputFormat.TEXT,
) -> None:
    """Install the bundled skill."""
    try:
        state = skill_install(scope, override=dir, force=force)
    except TotpError as exc:
        _fail(exc)
    _skill_say("install", state, format)


@skill_app.command("update")
def skill_update_command(
    scope: ScopeOption = Scope.PROJECT,
    dir: DirOption = None,
    format: FormatOption = OutputFormat.TEXT,
) -> None:
    """Refresh an installed skill from the bundled copy."""
    try:
        state = skill_update(scope, override=dir)
    except TotpError as exc:
        _fail(exc)
    _skill_say("update", state, format)


@skill_app.command("remove")
def skill_remove_command(
    scope: ScopeOption = Scope.PROJECT,
    dir: DirOption = None,
    format: FormatOption = OutputFormat.TEXT,
) -> None:
    """Remove an installed skill."""
    try:
        state = skill_remove(scope, override=dir)
    except TotpError as exc:
        _fail(exc)
    _skill_say("remove", state, format)


@skill_app.command("status")
def skill_status_command(
    scope: ScopeOption = Scope.PROJECT,
    dir: DirOption = None,
    format: FormatOption = OutputFormat.TEXT,
) -> None:
    """Report whether the skill is installed and current."""
    state = skill_status(scope, override=dir)
    _skill_say("status", state, format)


def _skill_say(action: str, state: Any, format: OutputFormat) -> None:
    """The skill commands answer in text like everything else.

    This is the command an agent runs to find out whether its own instructions are current, and
    it answers in the same shape as every other command: one line.
    """
    payload = {"action": action, **_skill_json(state)}
    if format is OutputFormat.JSON:
        _emit(payload)
        return
    _write(render.skill(payload))


def _skill_json(state: Any) -> dict[str, Any]:
    return {
        "scope": state.scope.value,
        "path": str(state.path),
        "status": state.status,
        "installed": state.installed,
        "up-to-date": state.up_to_date,
    }


# --- entry point -------------------------------------------------------------------------------


def apply_default_command(argv: list[str]) -> list[str]:
    """Insert `code` when argv looks like an account name.

    This is why the entry point exists: it is the supported way to have a default command in
    typer, and it keeps working across the versions that changed how typer builds its group.

    "Looks like an account name" is any first word that is not a known command and not a
    flag. A mistyped command therefore answers as an account name -- `totp lsit` becomes
    `code lsit` and says "no account named 'lsit'" -- and that is the trade, stated rather
    than hidden: a bare word can only ever mean one thing, and the thing it means is an
    account. The other side of the same coin is that an account can never be named like a
    command -- the store refuses those names at write time, because the word would always
    mean the command.
    """
    if len(argv) < 2:
        return argv
    first = argv[1]
    if first in _COMMANDS or first.startswith("-"):
        return argv
    return [argv[0], "code", *argv[1:]]


def main() -> None:
    """Console-script entry point."""
    sys.argv = apply_default_command(sys.argv)
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
