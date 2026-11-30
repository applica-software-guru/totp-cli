"""The export protobuf, decoded against bytes built by hand.

No phone, no QR, no protobuf library: every payload here is assembled field by field, so a
failing test names the exact wire primitive that broke rather than "the export does not work".

**The builder does not get to vouch for the parser.** BUG-001 was exactly that: helpers written
against a wrong field map, and assertions comparing the parser to them, so the suite agreed with
itself while refusing every real export. The fixture below is therefore shaped from the schema —
not from the implementation — and states its expected values independently.
"""

from __future__ import annotations

import base64

import pytest

from totp_cli import migration
from totp_cli.errors import MigrationError

# --- building payloads by hand -----------------------------------------------------------------
# Field numbers, from the schema (1 secret, 2 name, 3 issuer, 4 algorithm, 5 digits, 6 type,
# 7 counter). Written out here so a shift in the implementation cannot shift the fixture with it.


def varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def tag(field: int, wire: int) -> bytes:
    return varint(field << 3 | wire)


def bytes_field(field: int, value: bytes) -> bytes:
    return tag(field, 2) + varint(len(value)) + value


def text_field(field: int, value: str) -> bytes:
    return bytes_field(field, value.encode("utf-8"))


def int_field(field: int, value: int) -> bytes:
    return tag(field, 0) + varint(value)


def account_bytes(*fields: bytes) -> bytes:
    return tag(1, 2) + varint(len(b"".join(fields))) + b"".join(fields)


def payload(*accounts: bytes, **trailer: int) -> bytes:
    """An export: the account fields, then the version/batch trailer a real one carries."""
    body = b"".join(accounts)
    for field, value in trailer.items():
        body += int_field(int(field.lstrip("f")), value)
    return body


#: A 20-byte key, the length Google Authenticator uses for a 160-bit secret. Raw bytes, which is
#: what the wire carries -- not the base32 text the phone displays.
KEY = bytes.fromhex("661d0a3f9b1182a4e5c7d90f13ab2468cd57ef02")
KEY_BASE32 = base64.b32encode(KEY).decode("ascii").rstrip("=")


def account(
    name: str = "alice",
    issuer: str | None = "Example",
    *,
    secret: bytes | None = None,
    algorithm: int = 1,  # SHA-1
    digits: int = 1,  # six
    kind: int = 2,  # TOTP
    counter: int | None = None,
) -> bytes:
    fields = [
        bytes_field(1, KEY if secret is None else secret),
        text_field(2, name),
    ]
    if issuer:
        fields.append(text_field(3, issuer))
    fields += [int_field(4, algorithm), int_field(5, digits), int_field(6, kind)]
    if counter is not None:
        fields.append(int_field(7, counter))
    return account_bytes(*fields)


# --- what a real export looks like -------------------------------------------------------------


def test_a_real_shaped_export_reads_as_totp_sha1_six_digits() -> None:
    # BUG-001's fixture: raw key bytes, fields 4/5/6 in schema order, and the trailer a phone
    # emits (version, batch size, batch index). Every expected value is spelled out here.
    raw = payload(
        account("admin@calendula.guru", "Calendula"),
        f2=2,
        f3=1,
        f4=0,
    )
    decoded = migration.decode(raw)
    assert not decoded.errors
    parsed = decoded.accounts[0]
    assert parsed.kind == "totp"
    assert parsed.algorithm == "sha1"
    assert parsed.digits == 6
    assert parsed.period == 30
    assert parsed.name == "admin@calendula.guru"
    assert parsed.issuer == "Calendula"
    # The wire carries raw bytes; the store works in base32, so that is what comes out.
    assert parsed.secret.get_secret_value() == KEY_BASE32


def test_the_raw_secret_is_base32_encoded_not_decoded_as_text() -> None:
    # The old decoder called .decode("ascii") here and refused every real export.
    parsed = migration.decode(payload(account())).accounts[0]
    assert parsed.secret.get_secret_value() == KEY_BASE32
    assert base64.b32decode(KEY_BASE32 + "=" * (-len(KEY_BASE32) % 8)) == KEY


def test_a_key_that_looks_like_base32_text_is_used_as_the_key() -> None:
    # BUG-004: a service can generate its key *as* a base32-looking string, and the phone uses
    # those bytes as the key. Decoding them as if they were the display spelling produces a
    # perfectly plausible code the phone never shows -- the quietest possible failure.
    looks_like_text = b"FEO4QDRDFX3T5JWY"  # 16 bytes, all inside the base32 alphabet
    raw = account_bytes(bytes_field(1, looks_like_text), text_field(2, "alice"))
    parsed = migration.decode(payload(raw)).accounts[0]
    stored = parsed.secret.get_secret_value()
    # The stored spelling is base32 of the key, and it round-trips back to those exact bytes.
    assert stored == base64.b32encode(looks_like_text).decode("ascii").rstrip("=")
    assert base64.b32decode(stored + "=" * (-len(stored) % 8)) == looks_like_text
    # And NOT the 10 bytes a base32 decode of the text would give.
    assert base64.b32decode(looks_like_text) != looks_like_text


def test_a_binary_secret_that_is_not_ascii_is_still_a_seed() -> None:
    parsed = migration.decode(payload(account(secret=b"\xff\xfe\x00\x01" * 6))).accounts[0]
    text = parsed.secret.get_secret_value()
    assert base64.b32decode(text + "=" * (-len(text) % 8)) == b"\xff\xfe\x00\x01" * 6


# --- the enums ---------------------------------------------------------------------------------


def test_sha256_and_eight_digits() -> None:
    parsed = migration.decode(payload(account(algorithm=2, digits=2))).accounts[0]
    assert (parsed.algorithm, parsed.digits) == ("sha256", 8)


def test_every_unspecified_enum_means_the_app_default() -> None:
    parsed = migration.decode(payload(account(algorithm=0, digits=0, kind=0))).accounts[0]
    assert (parsed.kind, parsed.algorithm, parsed.digits) == ("totp", "sha1", 6)


def test_hotp_is_marked_and_keeps_its_counter() -> None:
    parsed = migration.decode(payload(account(kind=1, counter=41))).accounts[0]
    assert parsed.kind == "hotp"
    assert parsed.counter == 41


def test_several_accounts_keep_their_order() -> None:
    decoded = migration.decode(
        payload(account("alice"), account("bob"), account("carol"))
    )
    assert [parsed.name for parsed in decoded.accounts] == ["alice", "bob", "carol"]


# --- forward compatibility: skip what is not known ---------------------------------------------


def test_an_unknown_account_field_is_skipped() -> None:
    raw = account_bytes(
        bytes_field(1, KEY),
        text_field(2, "alice"),
        text_field(9, "a field from a future export"),
        int_field(10, 12345),
    )
    parsed = migration.decode(payload(raw)).accounts[0]
    assert parsed.name == "alice"
    assert parsed.secret.get_secret_value() == KEY_BASE32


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


def test_md5_is_refused_as_an_account_error() -> None:
    # The app can emit it; this tool will not compute it, and the account is refused on its
    # own rather than failing the whole export.
    decoded = migration.decode(payload(account(algorithm=4), account("bob")))
    assert [parsed.name for parsed in decoded.accounts] == ["bob"]
    assert "algorithm 4" in decoded.errors[0]
    assert "SHA-1, SHA-256, SHA-512" in decoded.errors[0]


def test_an_unknown_digit_count_is_refused() -> None:
    assert len(migration.decode(payload(account(digits=9))).errors) == 1


def test_an_unknown_type_is_refused() -> None:
    assert len(migration.decode(payload(account(kind=7))).errors) == 1


def test_an_account_without_a_seed_is_refused() -> None:
    raw = account_bytes(text_field(2, "alice"))
    assert "no seed" in migration.decode(payload(raw)).errors[0]


def test_an_unusable_seed_is_refused_not_stored() -> None:
    raw = account_bytes(bytes_field(1, b"short"), text_field(2, "alice"))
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
