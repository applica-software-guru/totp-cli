"""The encrypted store: round-trips, layering, and the refusals that teach."""

from __future__ import annotations

import os
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from totp_cli import accounts as store
from totp_cli.accounts import Account, Accounts, FileStore, check_name, slug
from totp_cli.errors import (
    AccountNameError,
    AccountNotFoundError,
    AccountReservedError,
    AccountUnreadableError,
    AccountUnspecifiedError,
    SeedError,
    StoreEmptyError,
    StoreError,
)

SEED = "JBSWY3DPEHPK3PXP"


def an_account(name: str = "github", **kwargs: object) -> Account:
    values: dict[str, object] = {
        "name": name,
        "issuer": "GitHub",
        "digits": 6,
        "period": 30,
        "algorithm": "sha1",
        "added_at": datetime(2026, 11, 30, 8, 41, tzinfo=timezone.utc),
    }
    values.update(kwargs)
    return Account(**values)  # type: ignore[arg-type]


# --- names -------------------------------------------------------------------------------------


def test_a_name_is_checked_for_all_three_places_it_lives() -> None:
    assert check_name("github") == "github"
    assert check_name("Bank-1_main") == "Bank-1_main"
    with pytest.raises(AccountNameError, match="letters, digits, dashes"):
        check_name("no spaces")
    with pytest.raises(AccountNameError, match="letters, digits, dashes"):
        check_name("-nope")


def test_a_command_name_is_refused_because_the_default_command_eats_it() -> None:
    with pytest.raises(AccountReservedError, match="could never be reached"):
        check_name("list")
    for reserved in ("code", "add", "import", "rm", "skill", "help", "version"):
        with pytest.raises(AccountReservedError):
            check_name(reserved)


def test_a_slug_turns_a_display_label_into_a_command_word() -> None:
    assert slug("mario@example.com") == "mario-example-com"
    assert slug("  Mario Rossi ") == "mario-rossi"
    assert slug("Bank_of_Nowhere") == "bank-of-nowhere"
    assert slug("!!!") == ""


def test_the_env_var_round_trip() -> None:
    assert store.env_var_for("gh-token") == "TOTP_CLI_ACCOUNT_GH_TOKEN"
    assert store.env_name_for("TOTP_CLI_ACCOUNT_GH_TOKEN") == "gh-token"


# --- the file store ----------------------------------------------------------------------------


def test_a_stored_account_round_trips(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    stored = file.get("github")
    assert stored is not None
    assert stored.name == "github"
    assert stored.issuer == "GitHub"
    assert stored.digits == 6
    assert stored.period == 30
    assert stored.algorithm == "sha1"
    assert stored.seed.get_secret_value() == SEED


def test_putting_over_a_name_replaces_it(tmp_path: Path) -> None:
    # Rotating a seed must not require a second command.
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    file.put(an_account(issuer="GitHub, Inc."), "GEZDGNBVGY3TQOJQ")
    stored = file.get("github")
    assert stored is not None
    assert stored.seed.get_secret_value() == "GEZDGNBVGY3TQOJQ"
    assert stored.issuer == "GitHub, Inc."
    assert file.entries() == [an_account(issuer="GitHub, Inc.")]


def test_the_file_holds_only_ciphertext_and_metadata(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    text = file.path.read_text(encoding="utf-8")
    assert SEED not in text
    assert "seed = \"gAAAA" in text


def test_the_files_are_private_at_creation(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    assert stat.S_IMODE(file.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.key_path().stat().st_mode) == 0o600


def test_no_key_is_minted_by_a_read(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    assert file.entries() == []
    assert not store.key_path().exists()


def test_a_missing_account_is_none_and_a_bad_key_is_a_clean_refusal(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    assert file.get("nothing") is None
    file.put(an_account(), SEED)
    # A valid but different key: whatever was encrypted with the old one is gone, and the
    # remedy is the same as for a lost one.
    store._write_private(store.key_path(), Fernet.generate_key())
    with pytest.raises(AccountUnreadableError, match="no way to recover"):
        file.get("github")


def test_a_key_file_that_is_not_a_key_is_named_not_guessed_at(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    store._write_private(store.key_path(), b"not-a-fernet-key")
    with pytest.raises(StoreError, match="not a usable key file"):
        file.get("github")


def test_a_broken_toml_is_named_not_guessed_at(tmp_path: Path) -> None:
    path = tmp_path / "accounts.toml"
    path.write_text("this is not toml [", encoding="utf-8")
    with pytest.raises(StoreError, match="not valid TOML"):
        FileStore(path).entries()


def test_an_unusable_seed_is_refused_at_put(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    with pytest.raises(SeedError):
        file.put(an_account(), "TOOSHORT")
    assert not file.path.exists()


def test_remove(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    assert file.remove("github") is True
    assert file.get("github") is None
    assert file.remove("github") is False


def test_entries_are_sorted_by_name(tmp_path: Path) -> None:
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account("zeta"), SEED)
    file.put(an_account("alpha"), SEED)
    assert [entry.name for entry in file.entries()] == ["alpha", "zeta"]


# --- resolution --------------------------------------------------------------------------------


def test_resolve_reads_the_store(tmp_path: Path) -> None:
    accounts = Accounts(store=FileStore(tmp_path / "accounts.toml"))
    accounts.put(an_account(), SEED)
    assert accounts.resolve("github").seed.get_secret_value() == SEED


def test_resolve_names_the_remedy_when_nothing_answers() -> None:
    accounts = Accounts(store=FileStore(Path("/nonexistent") / "accounts.toml"))
    with pytest.raises(AccountNotFoundError, match="Ask the user to run `totp add prod`"):
        accounts.resolve("prod")


def test_the_environment_wins_over_the_store(tmp_path: Path) -> None:
    accounts = Accounts(
        environ={"TOTP_CLI_ACCOUNT_GITHUB": "GEZDGNBVGY3TQOJQ"},
        store=FileStore(tmp_path / "accounts.toml"),
    )
    accounts.put(an_account(), SEED)
    assert accounts.resolve("github").seed.get_secret_value() == "GEZDGNBVGY3TQOJQ"


def test_the_environment_seed_is_validated_on_resolve() -> None:
    accounts = Accounts(environ={"TOTP_CLI_ACCOUNT_GITHUB": "TOOSHORT"})
    with pytest.raises(SeedError):
        accounts.resolve("github")


def test_entries_report_the_layer_and_dedupe_the_shadowed_copy(tmp_path: Path) -> None:
    # A name in both layers appears once, as the one resolution would use.
    accounts = Accounts(
        environ={"TOTP_CLI_ACCOUNT_GITHUB": "GEZDGNBVGY3TQOJQ"},
        store=FileStore(tmp_path / "accounts.toml"),
    )
    accounts.put(an_account(), SEED)
    entries = accounts.entries()
    assert [entry.name for entry in entries] == ["github"]
    assert entries[0].store == "env"


def test_only_is_convenience_not_guessing(tmp_path: Path) -> None:
    nowhere = FileStore(Path("/nonexistent") / "accounts.toml")
    with pytest.raises(StoreEmptyError, match="no accounts stored"):
        Accounts(store=nowhere).only()
    one = Accounts(environ={"TOTP_CLI_ACCOUNT_GITHUB": SEED}, store=nowhere)
    assert one.only().name == "github"
    several = Accounts(
        environ={"TOTP_CLI_ACCOUNT_GITHUB": SEED, "TOTP_CLI_ACCOUNT_BANK": SEED},
        store=nowhere,
    )
    with pytest.raises(AccountUnspecifiedError, match="2 accounts are stored"):
        several.only()


def test_the_directories_follow_xdg(tmp_path: Path) -> None:
    # The isolated XDG home: the store under config, the key under data, never beside each other.
    assert store.xdg_config_dir() == tmp_path / "home" / ".config" / "totp-cli"
    assert store.xdg_data_dir() == tmp_path / "home" / ".local" / "share" / "totp-cli"
    assert store.key_path() == (
        tmp_path / "home" / ".local" / "share" / "totp-cli" / "account.key"
    )


def test_the_key_path_env_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    elsewhere = tmp_path / "removable" / "key"
    monkeypatch.setenv("TOTP_CLI_KEY_FILE", str(elsewhere))
    assert store.key_path() == elsewhere
    file = FileStore(tmp_path / "accounts.toml")
    file.put(an_account(), SEED)
    assert elsewhere.is_file()
    assert os.stat(elsewhere).st_mode & 0o777 == 0o600
