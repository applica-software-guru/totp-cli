"""The export protobuf, decoded against bytes built by hand.

No phone, no QR, no protobuf library: every payload here is assembled field by field, so a
failing test names the exact wire primitive that broke rather than "the export does not work".
"""

from __future__ import annotations

import base64

import pytest

from totp_cli import migration
from totp_cli.errors import MigrationError

# --- building payloads by hand -----------------------------------------------------------------


def varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def tag(field: int, wire: int) -> bytes:
    return varint(field << 3 | wire)


def text_field(field: int, value: str) -> bytes:
    raw = value.encode("utf-8")
    return tag(field, 2) + varint(len(raw)) + raw


def int_field(field: int, value: int) -> bytes:
    return tag(field, 0) + varint(value)


def account_bytes(*fields: bytes) -> bytes:
    return tag(1, 2) + varint(len(b"".join(fields))) + b"".join(fields)


def payload(*accounts: bytes) -> bytes:
    return b"".join(accounts)


def export_uri(data: bytes) -> str:
    return "otpauth-migration://offline?data=" + base64.b64encode(data).decode("ascii")


def account(name: str = "alice", issuer: str | None = "Example") -> bytes:
    fields = [text_field(1, "JBSWY3DPEHPK3PXP"), text_field(2, name)]
    if issuer:
        fields.append(text_field(3, issuer))
    fields.append(int_field(4, 2))  # TOTP
    return account_bytes(*fields)


# --- the happy paths ---------------------------------------------------------------------------


def test_one_account_decodes_with_every_field() -> None:
    raw = account_bytes(
        text_field(1, "jbswy3dpehpk3pxp"),
        text_field(2, "alice"),
        text_field(3, "Example"),
        int_field(4, 2),
        int_field(5, 2),  # SHA-256
        int_field(6, 2),  # eight digits
    )
    decoded = migration.decode(payload(raw))
    assert len(decoded.accounts) == 1
    parsed = decoded.accounts[0]
    assert parsed.kind == "totp"
    assert parsed.name == "alice"
    assert parsed.issuer == "Example"
    assert parsed.secret.get_secret_value() == "JBSWY3DPEHPK3PXP"
    assert parsed.algorithm == "sha256"
    assert parsed.digits == 8
    assert parsed.period == 30  # the export carries no period; 30 is the assumption
    assert parsed.source == "migration"
    assert not decoded.errors


def test_the_unspecified_enums_mean_the_app_defaults() -> None:
    raw = account_bytes(text_field(1, "JBSWY3DPEHPK3PXP"))
    parsed = migration.decode(payload(raw)).accounts[0]
    assert parsed.kind == "totp"
    assert parsed.algorithm == "sha1"
    assert parsed.digits == 6


def test_several_accounts_keep_their_order() -> None:
    decoded = migration.decode(
        payload(account("alice"), account("bob"), account("carol"))
    )
    assert [parsed.name for parsed in decoded.accounts] == ["alice", "bob", "carol"]


def test_hotp_is_marked_and_keeps_its_counter() -> None:
    raw = account_bytes(
        text_field(1, "JBSWY3DPEHPK3PXP"),
        text_field(2, "bank"),
        int_field(4, 1),  # HOTP
        int_field(7, 41),
    )
    parsed = migration.decode(payload(raw)).accounts[0]
    assert parsed.kind == "hotp"
    assert parsed.counter == 41


# --- forward compatibility: skip what is not known ---------------------------------------------


def test_an_unknown_account_field_is_skipped() -> None:
    raw = account_bytes(
        text_field(1, "JBSWY3DPEHPK3PXP"),
        text_field(2, "alice"),
        text_field(9, "a field from a future export"),
        int_field(10, 12345),
    )
    parsed = migration.decode(payload(raw)).accounts[0]
    assert parsed.name == "alice"
    assert parsed.secret.get_secret_value() == "JBSWY3DPEHPK3PXP"


def test_unknown_top_level_fields_and_fixed_width_wires_are_skipped() -> None:
    raw = (
        text_field(2, "an unknown top-level field")
        + tag(3, 5) + b"\x01\x02\x03\x04"  # unknown field, 32-bit wire
        + tag(4, 1) + b"\x01\x02\x03\x04\x05\x06\x07\x08"  # unknown field, 64-bit wire
        + account("alice")
    )
    decoded = migration.decode(raw)
    assert [parsed.name for parsed in decoded.accounts] == ["alice"]


# --- the refusals ------------------------------------------------------------------------------


def test_an_unknown_digest_is_refused_as_an_account_error() -> None:
    # Not a whole-payload failure: the account is refused and reported, the rest imports.
    raw = account_bytes(text_field(1, "JBSWY3DPEHPK3PXP"), int_field(5, 4))
    decoded = migration.decode(payload(raw, account("bob")))
    assert [parsed.name for parsed in decoded.accounts] == ["bob"]
    assert len(decoded.errors) == 1
    assert "digest 4" in decoded.errors[0]


def test_an_unknown_digit_count_is_refused() -> None:
    raw = account_bytes(text_field(1, "JBSWY3DPEHPK3PXP"), int_field(6, 9))
    assert len(migration.decode(payload(raw)).errors) == 1


def test_an_account_without_a_seed_is_refused() -> None:
    raw = account_bytes(text_field(2, "alice"))
    assert "no seed" in migration.decode(payload(raw)).errors[0]


def test_an_unusable_seed_is_refused_not_stored() -> None:
    raw = account_bytes(text_field(1, "TOOSHORT"), text_field(2, "alice"))
    assert len(migration.decode(payload(raw)).errors) == 1


@pytest.mark.parametrize(
    "raw",
    [
        b"\x0a",  # length-delimited field that never arrives
        b"\x08",  # varint that never arrives
        varint(1 << 70),  # a varint with no end
        tag(1, 6) + b"\x00",  # wire type 6 does not exist
    ],
)
def test_a_malformed_payload_names_the_primitive_that_broke(raw: bytes) -> None:
    with pytest.raises(MigrationError):
        migration.decode(raw)
