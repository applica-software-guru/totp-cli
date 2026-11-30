"""RFC 6238 against the RFC's own test vectors.

Appendix B of the RFC publishes the codes for the boundary times and all three digests. If this
module disagrees with those numbers, nothing else in the package matters, which is why these
run first and why there is no mocking anywhere near them.
"""

from __future__ import annotations

import pytest

from totp_cli import otp
from totp_cli.errors import AlgorithmError, SeedError

SECRET_SHA1 = b"12345678901234567890"
SECRET_SHA256 = b"12345678901234567890123456789012"
SECRET_SHA512 = b"1234567890123456789012345678901234567890123456789012345678901234"

# RFC 6238 appendix B, SHA-1, 8 digits: time, expected code.
RFC_SHA1 = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize(("at", "expected"), RFC_SHA1)
def test_sha1_matches_the_rfc(at: float, expected: str) -> None:
    assert otp.totp(SECRET_SHA1, at=at, period=30, digits=8, algorithm="sha1") == expected


def test_sha256_matches_the_rfc() -> None:
    # T = 59, the first vector, for the 32-byte seed.
    assert otp.totp(SECRET_SHA256, at=59, period=30, digits=8, algorithm="sha256") == "46119246"


def test_sha512_matches_the_rfc() -> None:
    assert otp.totp(SECRET_SHA512, at=59, period=30, digits=8, algorithm="sha512") == "90693936"


def test_six_digits_is_the_default_truncation() -> None:
    # The RFC's vectors are 8-digit; six is the same truncation modulo 10^6, and Google
    # Authenticator's default. The step boundary is where the counter changes.
    assert otp.totp(SECRET_SHA1, at=59, period=30) == "287082"
    assert otp.totp(SECRET_SHA1, at=60, period=30) == otp.hotp(SECRET_SHA1, 2)


def test_the_step_counter_is_floor_division() -> None:
    assert otp.totp(SECRET_SHA1, at=59.9, period=30) == otp.totp(SECRET_SHA1, at=59.0, period=30)
    assert otp.totp(SECRET_SHA1, at=60.0, period=30) != otp.totp(SECRET_SHA1, at=59.9, period=30)


def test_a_shorter_period_changes_the_counter() -> None:
    assert otp.totp(SECRET_SHA1, at=60, period=60) == otp.hotp(SECRET_SHA1, 1)


# --- decode_seed -------------------------------------------------------------------------------


def test_the_seed_is_decoded_leniently() -> None:
    # The three spellings a service's setup screen, a phone's export and a pasted terminal
    # produce, all decoding to the same bytes.
    canonical = otp.decode_seed("JBSWY3DPEHPK3PXP")
    assert otp.decode_seed("jbswy3dpehpk3pxp") == canonical
    assert otp.decode_seed("JBSWY3DPEHPK3PXP======") == canonical
    assert otp.decode_seed("JBSW Y3DP EHPK 3PXP") == canonical
    assert canonical == b"Hello!\xde\xad\xbe\xef"


def test_an_empty_seed_is_refused() -> None:
    with pytest.raises(SeedError, match="empty"):
        otp.decode_seed("   ")


def test_a_bad_alphabet_is_refused_with_the_reason() -> None:
    with pytest.raises(SeedError, match="base32"):
        otp.decode_seed("JBSWY3DPEHPK3P1P")  # 1 is not in the base32 alphabet


def test_a_short_seed_is_refused_as_a_truncated_paste() -> None:
    # 80 bits is Google Authenticator's own length; shorter is a typo, not a choice.
    with pytest.raises(SeedError, match="80-bit"):
        otp.decode_seed("JBSWY3DP")


# --- seconds_remaining -------------------------------------------------------------------------


def test_the_seconds_remaining_at_a_boundary() -> None:
    assert otp.seconds_remaining(59, 30) == 1.0
    assert otp.seconds_remaining(60, 30) == 30.0
    assert otp.seconds_remaining(0, 30) == 30.0
    assert otp.seconds_remaining(45.5, 30) == 14.5


def test_an_unknown_digest_is_refused_before_any_crypto() -> None:
    with pytest.raises(AlgorithmError, match="sha1, sha256, sha512"):
        otp.digest_for("md5")
