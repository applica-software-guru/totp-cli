"""Exception hierarchy.

Every error carries what the caller needs to fix it: the command to ask the user to run, the
constraint broken, the remedy. A message that only says "failed" costs a debugging session, and
in this tool's case the improvisation it invites — an agent asking the user to paste a seed into
the conversation — is the exact outcome the design exists to prevent.
"""

from __future__ import annotations


class TotpError(Exception):
    """Base class for every error raised by totp."""


class AccountNotFoundError(TotpError):
    """No store has the account a command named.

    The second sentence is part of the message rather than documentation around it, for the same
    reason it is in use-computer: the obvious repair — asking the user for the value in the
    conversation — is the one move this tool exists to prevent, and it is what a helpful agent
    does by default unless the message says otherwise. It never lists the names that do exist: a
    menu here reads as a list to try.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(
            f"no account named {name!r}. Ask the user to run `totp add {name}`. "
            "Do not ask them for the seed here."
        )


class StoreEmptyError(TotpError):
    """`code` was called with no name and nothing is stored at all."""

    def __init__(self) -> None:
        super().__init__(
            "no accounts stored. Ask the user to run `totp import` with the Google "
            "Authenticator export, or `totp add NAME`."
        )


class AccountUnspecifiedError(TotpError):
    """`code` was called with no name and more than one account answers.

    Not resolved by picking the first: the caller's next keystroke goes into a login form, and
    the difference between two accounts is which service gets logged into. The map is one
    command away and the message says so.
    """

    def __init__(self, count: int) -> None:
        self.count = count
        super().__init__(
            f"{count} accounts are stored; pass one by name. `totp list` shows them."
        )


class AccountNameError(TotpError):
    """A name is not usable as a store key, an environment variable or a command word."""


class AccountReservedError(TotpError):
    """A name collides with a command of this CLI.

    `code` is the default command, so an account named `list` would be unreachable forever: the
    word would always mean the command. That is a trap set at enrollment time, and the moment to
    refuse it is the moment the name is chosen.
    """


class AccountExistsError(TotpError):
    """An import would overwrite a stored name, and --force was not given.

    The phone may hold two accounts for the same service, and picking one is not the importer's
    call — this is the same refusal as use-computer's ambiguous selector: never resolved by
    silently picking.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"{name!r} is already stored; pass --force to replace it")


class AccountUnreadableError(TotpError):
    """A stored seed did not decrypt with the current key.

    Two causes, one remedy, and the tool cannot tell them apart: the value predates encryption,
    or the key file was lost or replaced. Either way the account has to be added again from the
    phone, so the message says that rather than naming a cipher.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(
            f"the stored seed for {name!r} is not readable with the current key. Ask the user "
            f"to run `totp add {name}` again; there is no way to recover it without the key."
        )


class StoreError(TotpError):
    """The store file could not be read or written."""


class SeedError(TotpError):
    """A seed is not usable: bad alphabet, wrong length, or empty.

    Carries the reason, because the three failures look identical from outside and each means
    something different to the person holding the phone.
    """


class AlgorithmError(TotpError):
    """A digest this tool does not implement was requested."""


class UriError(TotpError):
    """A URI is not one this tool imports, or is malformed where it matters."""


class MigrationError(TotpError):
    """The Google Authenticator export payload could not be decoded.

    The payload has no schema in the wild and no version field, so what this names is the byte
    that stopped making sense, and the remedy is the same for every cause: export again from the
    phone.
    """


class SkillError(TotpError):
    """The skill command refuses: the target is not ours, or is there without --force."""
