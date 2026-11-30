"""The Google Authenticator export protobuf, decoded by hand.

The payload of ``otpauth-migration://offline?data=…`` is a protobuf ``MigrationPayload`` with no
published schema and no version field. The wire format is three primitives -- varint keys,
varint values, length-delimited bytes -- and the field numbers below are stable in every export
the app has ever produced, which is all a dependency-free decoder needs. A protobuf library
would add a generated module to maintain for a message that fits on one screen.

Unknown fields are skipped, wire-type aware, at every level: a future payload with an extra field
imports the accounts it can rather than failing whole, and a payload that cannot be parsed at all
names the byte that stopped making sense.

Field map of ``MigrationPayload.OtpParameters`` -- the schema every decoder of this format
agrees on, and the one a real export uses (BUG-001: an earlier version had 4/5/6 shuffled, and
the tests shared the mistake, so nothing failed loudly):

======  ===========  ==========================================================
field   wire         meaning
======  ===========  ==========================================================
1       bytes        the seed, **raw key bytes** -- not base32 text
2       string      the account name, as the app shows it
3       string      the issuer, as the app shows it
4       varint      algorithm: 0 unspecified, 1 SHA-1, 2 SHA-256, 3 SHA-512, 4 MD5
5       varint      digits: 0 unspecified, 1 six, 2 eight
6       varint      type: 0 unspecified, 1 HOTP, 2 TOTP
7       varint      the HOTP counter
======  ===========  ==========================================================

Top-level fields are ``1 otp_parameters``, ``2 version``, ``3 batch_size``, ``4 batch_index``;
the last three are read by nothing and skipped.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator

from pydantic import BaseModel, ConfigDict, SecretStr

from totp_cli import otp
from totp_cli.errors import MigrationError, SeedError
from totp_cli.uris import ParsedAccount

_TOTP = 2
_HOTP = 1

#: 0 is "unspecified" in every enum, and the unspecified value means the default the app itself
#: would use: SHA-1, six digits, TOTP. Every other number is refused rather than guessed, because
#: a digest that differs between the phone and this tool produces codes no server accepts, and
#: the difference is invisible from the outside.
_ALGORITHMS = {0: otp.SHA1, 1: otp.SHA1, 2: otp.SHA256, 3: otp.SHA512}
_DIGITS = {0: 6, 1: 6, 2: 8}
_TYPES = {0: "totp", 1: "hotp", 2: "totp"}

#: What the base32 *text* spelling of a seed can contain. Used to tell that spelling from the
#: raw-key-bytes one without a version field to consult -- see ``_seed_text``.
_BASE32_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")

#: The export carries no period field anywhere -- Google Authenticator generates every TOTP at
#: 30 seconds and the payload assumes it. This constant is that assumption, written down.
EXPORT_PERIOD = 30

#: One wire field: its number, its wire type, and its value (int for varints, bytes otherwise).
Field = tuple[int, int, "int | bytes"]


class MigrationPayload(BaseModel):
    """The decoded export: the accounts, and the accounts that had to be refused.

    One malformed account does not fail the whole payload -- the others import, and each
    refusal travels as a sentence so `import` can report it as a refused line. The accounts
    that could be read are not held hostage by the one that could not.
    """

    model_config = ConfigDict(frozen=True)

    accounts: tuple[ParsedAccount, ...]
    errors: tuple[str, ...] = ()


def decode(data: bytes) -> MigrationPayload:
    """Protobuf bytes to accounts, with unknown fields skipped at every level."""
    accounts: list[ParsedAccount] = []
    errors: list[str] = []
    for field, wire, value in _fields(data):
        # Top-level unknown fields are skipped the same way as per-account ones.
        if field == 1 and wire == 2:
            assert isinstance(value, bytes)
            try:
                accounts.append(_account(value))
            except MigrationError as exc:
                errors.append(str(exc))
    return MigrationPayload(accounts=tuple(accounts), errors=tuple(errors))


# --- the wire format ---------------------------------------------------------------------------


def _fields(data: bytes) -> Iterator[Field]:
    """Yield ``(field, wire_type, value)`` for every field in ``data``.

    Fixed-width wire types (5 and 1) are yielded as their raw bytes so a caller that cares can
    read them; here they only advance the cursor.
    """
    pos = 0
    size = len(data)
    while pos < size:
        tag, pos = _varint(data, pos)
        field, wire = tag >> 3, tag & 0x07
        if field == 0:
            raise MigrationError("field number 0 is not valid protobuf")
        if wire == 0:
            value, pos = _varint(data, pos)
            yield field, wire, value
        elif wire == 2:
            length, pos = _varint(data, pos)
            end = pos + length
            if end > size:
                raise MigrationError(
                    f"a length-delimited field of {length} bytes runs past the end of the payload"
                )
            yield field, wire, data[pos:end]
            pos = end
        elif wire == 5:
            yield field, wire, _take(data, pos, 4)
            pos += 4
        elif wire == 1:
            yield field, wire, _take(data, pos, 8)
            pos += 8
        else:
            raise MigrationError(f"wire type {wire} does not exist in protobuf")


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise MigrationError("the payload ends in the middle of a varint")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise MigrationError("a varint longer than 10 bytes is not valid protobuf")


def _take(data: bytes, pos: int, count: int) -> bytes:
    end = pos + count
    if end > len(data):
        raise MigrationError("a fixed-width field runs past the end of the payload")
    return data[pos:end]


# --- one account -------------------------------------------------------------------------------


def _account(data: bytes) -> ParsedAccount:
    secret = b""
    name: str | None = None
    issuer: str | None = None
    kind = "totp"
    algorithm = otp.SHA1
    digits = 6
    counter: int | None = None

    for field, wire, value in _fields(data):
        if field == 1 and wire == 2:
            assert isinstance(value, bytes)
            secret = value
        elif field == 2 and wire == 2:
            assert isinstance(value, bytes)
            name = _as_text(value, "account name")
        elif field == 3 and wire == 2:
            assert isinstance(value, bytes)
            issuer = _as_text(value, "issuer")
        elif field == 4 and wire == 0:
            assert isinstance(value, int)
            algorithm = _algorithm(value, name)
        elif field == 5 and wire == 0:
            assert isinstance(value, int)
            digits = _digit_count(value, name)
        elif field == 6 and wire == 0:
            assert isinstance(value, int)
            kind = _kind(value, name)
        elif field == 7 and wire == 0:
            assert isinstance(value, int)
            counter = value
        # Everything else is a field this decoder does not know, and skipping it is the
        # forward compatibility.

    if not secret:
        raise MigrationError(f"the account {name or '<unnamed>'!r} carries no seed")
    secret_text = _seed_text(secret, name)
    try:
        # Validated here, so nothing downstream stores an unusable seed; and refused as a
        # MigrationError so the account reports as a refused line instead of failing the
        # whole export.
        otp.decode_seed(secret_text)
    except SeedError as exc:
        raise MigrationError(
            f"the seed of {name or '<unnamed>'!r} is not usable: {exc}"
        ) from exc

    return ParsedAccount(
        kind=kind,
        name=name,
        issuer=issuer,
        secret=SecretStr("".join(secret_text.split())),
        digits=digits,
        period=EXPORT_PERIOD,
        algorithm=algorithm,
        counter=counter,
        source="migration",
    )


def _seed_text(raw: bytes, name: str | None) -> str:
    """The seed as base32 text, from whichever spelling the payload carries.

    Google Authenticator puts the **raw key bytes** in this field (BUG-001: the first version
    of this decoder read it as ASCII and refused every real export). Some other exporters put
    the base32 text there instead, so both are accepted.

    The ambiguity is decided by content, not by guessing: base32 text consists only of A-Z and
    2-7 (plus optional padding and whitespace), and a random key landing entirely inside that
    26-character slice of the byte range is about 1 in 10^25 over a 20-byte secret. Anything
    else is key material, and is encoded for the store -- which is the spelling the rest of the
    tool works in.
    """
    try:
        text = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return base64.b32encode(raw).decode("ascii").rstrip("=")
    compact = "".join(text.split()).upper().rstrip("=")
    if len(compact) >= 16 and all(ch in _BASE32_ALPHABET for ch in compact):
        return compact
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _as_text(value: bytes, what: str) -> str:
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MigrationError(f"the {what} is not valid UTF-8 ({exc})") from exc


def _algorithm(value: int, name: str | None) -> str:
    found = _ALGORITHMS.get(value)
    if found is None:
        # MD5 (4) lands here too: the app can emit it, this tool will not compute it, and a
        # digest guessed wrong produces codes no server accepts.
        raise MigrationError(
            f"the account {name or '<unnamed>'!r} uses algorithm {value}, which is not one of "
            "SHA-1, SHA-256, SHA-512. Refusing rather than guessing a different one, because a "
            "mismatch produces codes no server accepts"
        )
    return found


def _digit_count(value: int, name: str | None) -> int:
    found = _DIGITS.get(value)
    if found is None:
        raise MigrationError(
            f"the account {name or '<unnamed>'!r} uses digit count {value}, which is neither "
            "six nor eight"
        )
    return found


def _kind(value: int, name: str | None) -> str:
    found = _TYPES.get(value)
    if found is None:
        raise MigrationError(
            f"the account {name or '<unnamed>'!r} has type {value}, which is neither HOTP nor "
            "TOTP"
        )
    return found
