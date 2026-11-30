"""totp: the two-factor half of a login, for computer-use agents.

The acting half of a pair with use-computer: it types the password from its secret store, this
tool supplies the code the form is waiting for, and neither ever reads the other's secret.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from totp_cli.accounts import (
    Account,
    AccountEntry,
    Accounts,
    StoredAccount,
    check_name,
    env_var_for,
    slug,
)
from totp_cli.errors import (
    AccountExistsError,
    AccountNameError,
    AccountNotFoundError,
    AccountReservedError,
    AccountUnreadableError,
    AccountUnspecifiedError,
    AlgorithmError,
    MigrationError,
    SeedError,
    SkillError,
    StoreEmptyError,
    StoreError,
    TotpError,
    UriError,
)
from totp_cli.migration import MigrationPayload
from totp_cli.migration import decode as decode_migration
from totp_cli.otp import (
    ALGORITHMS,
    DEFAULT_ALGORITHM,
    DEFAULT_DIGITS,
    DEFAULT_PERIOD,
    hotp,
    seconds_remaining,
    totp,
)
from totp_cli.uris import ParsedAccount, parse_migration_uri, parse_otpauth

#: The distribution name on PyPI, which differs from the command and the import package:
#: `totp-cli` and `totp` are both taken there by unrelated projects. importlib.metadata is keyed
#: by the distribution, so this is the name that must appear here.
DISTRIBUTION = "totp-authenticator-cli"

try:
    __version__ = version(DISTRIBUTION)
except PackageNotFoundError:  # pragma: no cover - source checkout without an install
    __version__ = "0.0.0"

__all__ = [
    "ALGORITHMS",
    "DEFAULT_ALGORITHM",
    "DEFAULT_DIGITS",
    "DEFAULT_PERIOD",
    "DISTRIBUTION",
    "Account",
    "AccountEntry",
    "AccountExistsError",
    "AccountNameError",
    "AccountNotFoundError",
    "AccountReservedError",
    "AccountUnspecifiedError",
    "AccountUnreadableError",
    "Accounts",
    "AlgorithmError",
    "MigrationError",
    "MigrationPayload",
    "ParsedAccount",
    "SeedError",
    "SkillError",
    "StoredAccount",
    "StoreEmptyError",
    "StoreError",
    "TotpError",
    "UriError",
    "__version__",
    "check_name",
    "decode_migration",
    "env_var_for",
    "hotp",
    "parse_migration_uri",
    "parse_otpauth",
    "seconds_remaining",
    "slug",
    "totp",
]
