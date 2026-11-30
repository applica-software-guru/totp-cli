"""The two URI shapes, parsed purely."""

from __future__ import annotations

import base64

import pytest

from totp_cli.errors import UriError
from totp_cli.uris import decode_lenient_base64, parse_migration_uri, parse_otpauth

FULL = (
    "otpauth://totp/Example:alice%40google.com?secret=JBSWY3DPEHPK3PXP"
    "&issuer=Example&digits=8&period=60&algorithm=SHA256"
)


def test_a_full_uri_is_parsed_completely() -> None:
    parsed = parse_otpauth(FULL)
    assert parsed.kind == "totp"
    assert parsed.name == "alice@google.com"
    assert parsed.issuer == "Example"
    assert parsed.secret.get_secret_value() == "JBSWY3DPEHPK3PXP"
    assert parsed.digits == 8
    assert parsed.period == 60
    assert parsed.algorithm == "sha256"
    assert parsed.source == "otpauth"
    assert parsed.counter is None


def test_a_minimal_uri_takes_the_defaults() -> None:
    parsed = parse_otpauth("otpauth://totp/alice?secret=jbswy3dpehpk3pxp")
    assert parsed.issuer is None
    assert parsed.digits == 6
    assert parsed.period == 30
    assert parsed.algorithm == "sha1"


def test_the_label_prefix_is_the_issuer_when_there_is_no_parameter() -> None:
    parsed = parse_otpauth("otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP")
    assert parsed.name == "alice"
    assert parsed.issuer == "Example"


def test_the_issuer_parameter_wins_over_the_label_prefix() -> None:
    # How the services that emit both mean it.
    parsed = parse_otpauth(
        "otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP&issuer=Other"
    )
    assert parsed.issuer == "Other"
    assert parsed.name == "alice"


def test_a_dashed_algorithm_spelling_is_accepted() -> None:
    parsed = parse_otpauth(
        "otpauth://totp/a?secret=JBSWY3DPEHPK3PXP&algorithm=SHA-256"
    )
    assert parsed.algorithm == "sha256"


def test_a_hotp_uri_needs_a_counter() -> None:
    with pytest.raises(UriError, match="counter"):
        parse_otpauth("otpauth://hotp/alice?secret=JBSWY3DPEHPK3PXP")
    parsed = parse_otpauth("otpauth://hotp/alice?secret=JBSWY3DPEHPK3PXP&counter=5")
    assert parsed.kind == "hotp"
    assert parsed.counter == 5


def test_a_bad_scheme_is_refused() -> None:
    with pytest.raises(UriError, match="not an otpauth URI"):
        parse_otpauth("https://example.com/setup?secret=JBSWY3DPEHPK3PXP")


def test_an_unknown_type_is_refused() -> None:
    with pytest.raises(UriError, match="neither totp nor hotp"):
        parse_otpauth("otpauth://webauthn/alice?secret=JBSWY3DPEHPK3PXP")


def test_a_missing_secret_is_refused() -> None:
    with pytest.raises(UriError, match="no secret"):
        parse_otpauth("otpauth://totp/alice")


def test_an_impossible_digits_value_is_refused() -> None:
    with pytest.raises(UriError, match="digits"):
        parse_otpauth("otpauth://totp/a?secret=JBSWY3DPEHPK3PXP&digits=7")


def test_an_unknown_algorithm_is_refused() -> None:
    with pytest.raises(UriError, match="algorithm"):
        parse_otpauth("otpauth://totp/a?secret=JBSWY3DPEHPK3PXP&algorithm=MD5")


def test_an_unusable_secret_is_refused_at_parse() -> None:
    # Nothing downstream should ever store a seed that cannot generate a code.
    with pytest.raises(UriError, match="not a usable seed"):
        parse_otpauth("otpauth://totp/a?secret=TOOSHORT")


# --- the migration URI -------------------------------------------------------------------------


def test_a_migration_uri_decodes_in_every_alphabet_spelling() -> None:
    data = b"\x0a\x10JBSWY3DPEHPK3PXP"  # one account, its base32 seed as bytes
    standard = base64.b64encode(data).decode("ascii")
    urlsafe = standard.replace("+", "-").replace("/", "_")
    unpadded = urlsafe.rstrip("=")
    assert parse_migration_uri(f"otpauth-migration://offline?data={standard}") == data
    assert parse_migration_uri(f"otpauth-migration://offline?data={urlsafe}") == data
    assert parse_migration_uri(f"otpauth-migration://offline?data={unpadded}") == data


def test_a_migration_uri_without_data_is_refused() -> None:
    with pytest.raises(UriError, match="no data"):
        parse_migration_uri("otpauth-migration://offline")


def test_an_undecodable_payload_is_refused() -> None:
    with pytest.raises(UriError, match="base64"):
        parse_migration_uri("otpauth-migration://offline?data=%2A%2A%2A")


def test_lenient_base64_matches_the_strict_one_on_valid_input() -> None:
    data = bytes(range(64))
    assert decode_lenient_base64(base64.b64encode(data).decode()) == data


def test_a_payload_whose_base64_contains_plus_and_slash_survives_the_query() -> None:
    # BUG-002: parse_qsl turns an unescaped `+` into a space, and base64 is full of them.
    # These bytes are chosen so the standard alphabet produces both `+` and `/`.
    data = bytes.fromhex("fbffbf" * 8)
    encoded = base64.b64encode(data).decode("ascii")
    assert "+" in encoded and "/" in encoded
    assert parse_migration_uri(f"otpauth-migration://offline?data={encoded}") == data
    # Percent-escaped, the spelling a correctly built URI uses: also fine.
    from urllib.parse import quote

    assert parse_migration_uri(f"otpauth-migration://offline?data={quote(encoded)}") == data


# --- BUG-003: a corrupt payload names the culprit ----------------------------------------------


def test_a_literal_percent_is_named_and_explained() -> None:
    # What double encoding leaves behind: %3D%3D arrived as %253D%253D and was unquoted once.
    with pytest.raises(UriError) as caught:
        parse_migration_uri("otpauth-migration://offline?data=ClAK%253D%253D")
    message = str(caught.value)
    assert "'%' at offset 4 is not base64" in message
    assert "percent-encoded twice" in message
    assert "pipe the file" in message


def test_any_other_stray_character_is_named_with_its_offset() -> None:
    with pytest.raises(UriError) as caught:
        parse_migration_uri("otpauth-migration://offline?data=ClAK!EAA")
    assert "'!' at offset 4 is not base64" in str(caught.value)


def test_a_truncated_payload_says_so_instead_of_blaming_a_character() -> None:
    # Nine characters: no stray character to name, so the message must point at the length and
    # at pasting it again, or the caller will hunt for a bad byte that is not there.
    with pytest.raises(UriError) as caught:
        parse_migration_uri("otpauth-migration://offline?data=ClAKEEAAA")
    message = str(caught.value)
    assert "one character too many for base64" in message
    assert "paste it again from the source" in message
