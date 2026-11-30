"""The account store: a seed the agent uses and never reads.

One invariant holds this module together -- *the seed never enters the agent's context*. So
there is no function here that returns every seed at once, nothing renders a seed, and the only
way out of a store is :meth:`Accounts.resolve`, called by the ``code`` command about to derive
one six-digit value from it.

The seed is a ``SecretStr`` from the moment it is decrypted, which masks it in a ``repr``, a log
line and a traceback. That is defence in depth rather than the mechanism: the mechanism is that
the store file only ever holds ciphertext, and the TOML writer is handed encrypted values.

The seed is encrypted with a Fernet key that lives in the XDG **data** directory while the
ciphertext lives in the XDG **config** directory. That separation is the whole point: it does not
stop a process running as the user -- which could read both, and could more simply just run
``totp code`` -- but it does stop a ``~/.config`` that gets synced, committed to a dotfiles
repository or pasted into a bug report from carrying usable seeds.

There is one global store and no per-project one, deliberately: an account is a fact about the
person, not the repository, and a project-local seed file is one ``git add -A`` away from being
committed with the code it guards.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, SecretStr

from totp_cli import otp
from totp_cli.errors import (
    AccountNameError,
    AccountNotFoundError,
    AccountReservedError,
    AccountUnreadableError,
    AccountUnspecifiedError,
    StoreEmptyError,
    StoreError,
)

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised on 3.10 only
    import tomli as tomllib

STORE_FILENAME = "accounts.toml"

#: The key file, in the XDG *data* directory -- deliberately not beside the ciphertext. A key
#: next to the data is theatre: whatever copies one copies the other, and the thing this
#: protects against is a `~/.config` that gets synced, committed or pasted somewhere.
KEY_FILENAME = "account.key"

#: Overrides that path, so the key can live on a removable drive or under a different sync policy.
KEY_FILE_ENV = "TOTP_CLI_KEY_FILE"

#: Supplies a seed from the environment, for a machine with nobody sitting at it to answer a
#: prompt. Dashes in the name become underscores. Plaintext by design: the environment of a
#: process is readable by that process and its children, and pretending otherwise would be
#: theatre. What it buys is a machine where the seed never touches disk.
ENV_ACCOUNT_PREFIX = "TOTP_CLI_ACCOUNT_"

APP_DIR = "totp-cli"

#: A name goes into a TOML key and into an environment variable, and it is the word the agent
#: types after the command, so it is constrained to what is unambiguous in all three.
_VALID_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

#: Names the default command can never reach: a first word that is one of these is a command,
#: not an account. Refused at write time, because the moment the name is chosen is the last
#: moment anyone is looking.
RESERVED_NAMES = frozenset({"code", "add", "import", "list", "rm", "skill", "help", "version"})


# --- names -------------------------------------------------------------------------------------


def check_name(name: str) -> str:
    """A usable account name, or the refusal that says which rule it broke."""
    if name in RESERVED_NAMES:
        raise AccountReservedError(
            f"{name!r} is a command of this CLI; an account named that could never be reached "
            "through `totp <name>`. Choose another."
        )
    if not _VALID_NAME.match(name):
        raise AccountNameError(
            f"{name!r} is not a usable account name; use letters, digits, dashes and "
            "underscores, starting with a letter or a digit"
        )
    return name


def env_var_for(name: str) -> str:
    return ENV_ACCOUNT_PREFIX + name.replace("-", "_").upper()


def env_name_for(var: str) -> str:
    return var[len(ENV_ACCOUNT_PREFIX) :].lower().replace("_", "-")


def slug(text: str) -> str:
    """An account name from a display label: lowercase, dashes, nothing else.

    ``GitHub: mario@example.com``'s name part becomes ``mario-example-com``. The label is a
    display string, not a word; the slug is the word, and the full label survives as metadata.
    """
    dashed = re.sub(r"[^a-z0-9]+", "-", text.strip().lower())
    return dashed.strip("-")


# --- directories -------------------------------------------------------------------------------


def xdg_config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(base).expanduser() / APP_DIR


def xdg_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(base).expanduser() / APP_DIR


def key_path() -> Path:
    """Where the key lives. Never beside the ciphertext."""
    override = os.environ.get(KEY_FILE_ENV)
    if override:
        return Path(override).expanduser()
    return xdg_data_dir() / KEY_FILENAME


# --- the key -----------------------------------------------------------------------------------


def _write_private(path: Path, data: bytes) -> None:
    """Write a file only its owner can read, private **at creation**.

    chmod afterwards leaves a window in which the file is world-readable, and what is readable
    in that window is either the seed or the key to it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.chmod(path, 0o600)


def _read_key() -> Fernet | None:
    """The cipher, or ``None`` when no key has ever been minted."""
    path = key_path()
    if not path.is_file():
        return None
    try:
        return Fernet(path.read_bytes().strip())
    except (OSError, ValueError) as exc:
        raise StoreError(
            f"{path} is not a usable key file: {exc}. Move it aside and add the accounts "
            "again; there is no way to recover them without it."
        ) from exc


def _mint_key() -> Fernet:
    """The cipher, minting a key if there is none.

    Only ever called from a write. A `totp list` on a machine that has never stored anything
    must not leave a key file behind.
    """
    existing = _read_key()
    if existing is not None:
        return existing
    _write_private(key_path(), Fernet.generate_key())
    found = _read_key()
    assert found is not None
    return found


# --- the models --------------------------------------------------------------------------------


class Account(BaseModel):
    """One enrolled account, without its seed. What ``list`` is allowed to know."""

    model_config = ConfigDict(frozen=True)

    name: str
    issuer: str | None = None
    digits: int
    period: int
    algorithm: str
    added_at: datetime | None = None


class StoredAccount(Account):
    """An account plus its seed: the only shape that can derive a code.

    Exists only inside this module and the ``code`` command's frame, so no function that takes
    an :class:`Account` can accidentally reach a seed.
    """

    seed: SecretStr


class AccountEntry(Account):
    """One row of ``list``: an account plus the layer it came from."""

    store: Literal["global", "env"]


# --- the file store ----------------------------------------------------------------------------


class FileStore:
    """An ``accounts.toml``, read one account at a time."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            return {}
        try:
            with self.path.open("rb") as handle:
                loaded: dict[str, Any] = tomllib.load(handle)
        except OSError as exc:
            raise StoreError(f"cannot read {self.path}: {exc}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise StoreError(f"{self.path} is not valid TOML: {exc}") from exc
        section = loaded.get("accounts")
        return section if isinstance(section, dict) else {}

    def get(self, name: str) -> StoredAccount | None:
        """The account and its decrypted seed, or ``None`` when it is not stored.

        Raises:
            AccountUnreadableError: when the stored seed does not decrypt with the current key.
        """
        entry = self._read().get(name)
        if not isinstance(entry, dict):
            return None
        raw_seed = entry.get("seed")
        if not isinstance(raw_seed, str):
            return None
        cipher = _read_key()
        if cipher is None:
            raise AccountUnreadableError(name)
        try:
            seed = cipher.decrypt(raw_seed.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            # Authenticated encryption is what makes this a clean failure: a wrong key cannot
            # produce a plausible seed that then generates codes no server accepts.
            raise AccountUnreadableError(name) from exc
        return StoredAccount(
            name=name,
            issuer=_optional_str(entry.get("issuer")),
            digits=_digits(entry.get("digits", otp.DEFAULT_DIGITS)),
            period=_period(entry.get("period", otp.DEFAULT_PERIOD)),
            algorithm=_algorithm(entry.get("algorithm", otp.DEFAULT_ALGORITHM)),
            added_at=_parse_time(entry.get("added-at")),
            seed=SecretStr(seed),
        )

    def entries(self) -> list[Account]:
        found: list[Account] = []
        for name, entry in sorted(self._read().items()):
            if not isinstance(entry, dict):
                continue
            found.append(
                Account(
                    name=name,
                    issuer=_optional_str(entry.get("issuer")),
                    digits=_digits(entry.get("digits", otp.DEFAULT_DIGITS)),
                    period=_period(entry.get("period", otp.DEFAULT_PERIOD)),
                    algorithm=_algorithm(entry.get("algorithm", otp.DEFAULT_ALGORITHM)),
                    added_at=_parse_time(entry.get("added-at")),
                )
            )
        return found

    def put(self, account: Account, seed: str) -> None:
        """Store an account, replacing one of the same name.

        Rotating a seed must not require a second command, or it gets done by editing the
        file -- which is how a seed ends up in an editor's undo history.
        """
        check_name(account.name)
        otp.decode_seed(seed)
        entries = self._read()
        entries[account.name] = {
            "seed": _mint_key().encrypt(seed.encode("utf-8")).decode("ascii"),
            "issuer": account.issuer,
            "digits": account.digits,
            "period": account.period,
            "algorithm": account.algorithm,
            "added-at": (account.added_at or datetime.now(timezone.utc)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }
        self._write(entries)

    def remove(self, name: str) -> bool:
        entries = self._read()
        if name not in entries:
            return False
        del entries[name]
        self._write(entries)
        return True

    def _write(self, entries: dict[str, dict[str, Any]]) -> None:
        # Only ever sees ciphertext: the `seed` of every entry was encrypted by `put`, and
        # nothing else in this module writes the file.
        lines = [
            "# Written by `totp add` / `totp import`. Each seed is encrypted with the key in",
            "# the XDG data directory; without that key this file is useless, and without this",
            "# file the key is. Mode 0600, and still not something to commit.",
            "",
            "[accounts]",
        ]
        for name, entry in sorted(entries.items()):
            issuer = entry.get("issuer")
            lines += [
                "",
                f"[accounts.{_toml_key(name)}]",
                f"seed = {_toml_string(str(entry['seed']))}",
            ]
            if issuer is not None:
                lines.append(f"issuer = {_toml_string(str(issuer))}")
            lines += [
                f"digits = {int(entry['digits'])}",
                f"period = {int(entry['period'])}",
                f"algorithm = {_toml_string(str(entry['algorithm']))}",
                f"added-at = {_toml_string(str(entry['added-at']))}",
            ]
        _write_private(self.path, ("\n".join(lines) + "\n").encode("utf-8"))


def _optional_str(raw: Any) -> str | None:
    return raw if isinstance(raw, str) and raw else None


def _digits(raw: Any) -> int:
    return 6 if str(raw) == "6" else 8


def _period(raw: Any) -> int:
    return int(raw) if isinstance(raw, int) else otp.DEFAULT_PERIOD


def _algorithm(raw: Any) -> str:
    return raw if raw in otp.ALGORITHMS else otp.DEFAULT_ALGORITHM


def _parse_time(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _toml_string(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _toml_key(value: str) -> str:
    return value if _VALID_NAME.match(value) else _toml_string(value)


# --- resolution --------------------------------------------------------------------------------


def global_store() -> FileStore:
    """The one store: a credential is a fact about the person, not the project."""
    return FileStore(xdg_config_dir() / STORE_FILENAME)


class Accounts:
    """Resolution across the environment and the store."""

    def __init__(
        self, *, environ: dict[str, str] | None = None, store: FileStore | None = None
    ) -> None:
        self._environ = dict(os.environ if environ is None else environ)
        self._store = store if store is not None else global_store()

    @property
    def path(self) -> Path:
        return self._store.path

    def resolve(self, name: str) -> StoredAccount:
        """The account and its seed, environment first, then the store.

        Raises:
            AccountNotFoundError: when neither layer has it.
            SeedError: when an environment seed is not usable base32.
        """
        from_env = self._environ.get(env_var_for(name))
        if from_env is not None:
            otp.decode_seed(from_env)
            return StoredAccount(
                name=name, digits=otp.DEFAULT_DIGITS, period=otp.DEFAULT_PERIOD,
                algorithm=otp.DEFAULT_ALGORITHM, seed=SecretStr(from_env),
            )
        found = self._store.get(name)
        if found is None:
            raise AccountNotFoundError(name)
        return found

    def only(self) -> StoredAccount:
        """The account when exactly one answers to no name at all.

        Omitted-name resolution is convenience, not guessing: with one account there is nothing
        to disambiguate, and with several the error points at ``list`` rather than picking.
        """
        entries = self.entries()
        if not entries:
            raise StoreEmptyError()
        if len(entries) > 1:
            raise AccountUnspecifiedError(len(entries))
        return self.resolve(entries[0].name)

    def entries(self) -> list[AccountEntry]:
        """Every account, with the layer it came from. Never a seed.

        A name present in both layers is reported once, as the environment one -- which is the
        one ``resolve`` would use, and reporting the shadowed copy would be reporting an account
        whose code nothing will ever generate.
        """
        seen: dict[str, AccountEntry] = {}
        for account in self._store.entries():
            seen[account.name] = AccountEntry(**account.model_dump(), store="global")
        for var in self._environ:
            if not var.startswith(ENV_ACCOUNT_PREFIX):
                continue
            name = env_name_for(var)
            if name in seen:
                seen[name] = AccountEntry(**seen[name].model_dump(exclude={"store"}), store="env")
            else:
                seen[name] = AccountEntry(
                    name=name,
                    digits=otp.DEFAULT_DIGITS,
                    period=otp.DEFAULT_PERIOD,
                    algorithm=otp.DEFAULT_ALGORITHM,
                    store="env",
                )
        return sorted(seen.values(), key=lambda entry: entry.name)

    def put(self, account: Account, seed: str) -> None:
        self._store.put(account, seed)

    def remove(self, name: str) -> bool:
        return self._store.remove(name)
