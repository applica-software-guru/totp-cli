"""RFC 4226 and RFC 6238, on the standard library alone.

No pyotp, no otplib: the algorithm is eleven lines, the vectors are published by the RFC itself,
and a dependency would add a supply chain to guard for code that is easier to read than a
dependency's source is to audit. The clock is always a parameter -- no function here reads
``time``, because no test should ever have to wait thirty real seconds to check a boundary.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import struct
from collections.abc import Callable

from totp_cli.errors import AlgorithmError, SeedError

#: The three digests RFC 6238 names and Google Authenticator emits.
SHA1 = "sha1"
SHA256 = "sha256"
SHA512 = "sha512"
ALGORITHMS = (SHA1, SHA256, SHA512)

DEFAULT_ALGORITHM = SHA1
DEFAULT_DIGITS = 6
DEFAULT_PERIOD = 30

#: Google Authenticator's own seeds are 80 bits. Shorter than that is a typo, not a choice,
#: and a typo that works is worse than one that fails: half a seed produces plausible codes that
#: no server will ever accept, and the failure surfaces at login time, far from its cause.
MIN_SEED_BYTES = 10

_DIGESTS: dict[str, Callable[..., hashlib._Hash]] = {
    SHA1: hashlib.sha1,
    SHA256: hashlib.sha256,
    SHA512: hashlib.sha512,
}


def digest_for(algorithm: str) -> Callable[..., hashlib._Hash]:
    """The hashlib constructor for an algorithm name, or the refusal that names it."""
    try:
        return _DIGESTS[algorithm]
    except KeyError:
        known = ", ".join(ALGORITHMS)
        raise AlgorithmError(f"{algorithm!r} is not a usable algorithm; one of {known}") from None


def decode_seed(text: str) -> bytes:
    """A base32 seed, decoded leniently.

    Uppercase or lowercase, padded or not, with whitespace anywhere -- the three spellings a
    service's setup screen, a phone's export and a pasted terminal all produce. Everything else
    is refused with the reason.
    """
    cleaned = "".join(text.split()).upper().rstrip("=")
    if not cleaned:
        raise SeedError("the seed is empty")
    padding = "=" * (-len(cleaned) % 8)
    try:
        raw = base64.b32decode(cleaned + padding)
    except (binascii.Error, ValueError) as exc:
        raise SeedError(f"not valid base32 ({exc}); a seed uses A-Z and 2-7 only") from exc
    if len(raw) < MIN_SEED_BYTES:
        raise SeedError(
            f"the seed decodes to {len(raw)} bytes, under the {MIN_SEED_BYTES}-byte (80-bit) "
            "minimum -- Google Authenticator's own seeds are exactly that long, so shorter is a "
            "truncated paste, not a choice"
        )
    return raw


def hotp(
    seed: bytes,
    counter: int,
    *,
    digits: int = DEFAULT_DIGITS,
    algorithm: str = DEFAULT_ALGORITHM,
) -> str:
    """RFC 4226: HMAC over the counter, dynamic truncation, modulo, zero-padded."""
    digest = hmac.new(seed, struct.pack(">Q", counter), digest_for(algorithm)).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % (10**digits):0{digits}d}"


def totp(
    seed: bytes,
    *,
    at: float,
    period: int = DEFAULT_PERIOD,
    digits: int = DEFAULT_DIGITS,
    algorithm: str = DEFAULT_ALGORITHM,
) -> str:
    """RFC 6238: HOTP at the step the moment ``at`` falls in."""
    return hotp(seed, int(at // period), digits=digits, algorithm=algorithm)


def seconds_remaining(at: float, period: int = DEFAULT_PERIOD) -> float:
    """How much of the step containing ``at`` is still ahead of it.

    This is the *safe* validity: servers commonly accept the neighbouring steps too, but
    counting on that would turn a margin into an obligation, so nothing here does.
    """
    return float(period - (at % period))
