"""otpauth:// and otpauth-migration:// parsing, pure.

The two shapes an account can arrive in, turned into :class:`ParsedAccount` objects with every
leniency -- padding, case, percent-encoding, url-safe base64 -- decided and tested here, so
nothing downstream ever sees a raw URI again.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
from typing import TypeVar
from urllib.parse import parse_qsl, unquote, urlsplit

from pydantic import BaseModel, ConfigDict, SecretStr

from totp_cli import otp
from totp_cli.errors import SeedError, UriError


#: The label's name and issuer, as the phone shows them. Kept as metadata; the store key is a
#: slug of the name, derived in ``accounts``.
class ParsedAccount(BaseModel):
    """One account out of a URI, before it is stored."""

    model_config = ConfigDict(frozen=True)

    kind: str  # "totp" | "hotp"; hotp is the value that triggers the import skip
    name: str | None
    issuer: str | None
    secret: SecretStr
    digits: int
    period: int
    algorithm: str
    counter: int | None = None
    source: str  # "otpauth" | "migration"


_T = TypeVar("_T")
_DIGIT_CHOICES: dict[str, int] = {"6": 6, "8": 8}
_ALGORITHM_CHOICES: dict[str, str] = {
    "sha1": otp.SHA1,
    "sha256": otp.SHA256,
    "sha512": otp.SHA512,
}


def parse_otpauth(uri: str) -> ParsedAccount:
    """``otpauth://totp/Issuer:Name?secret=…&digits=…&period=…&algorithm=…``.

    The label is percent-decoded and split on its first colon; the ``issuer`` parameter wins over
    the label's prefix, which is how the services that emit both mean it. ``counter`` is required
    for ``hotp`` and ignored for ``totp`` -- some setup screens carry a stale one.
    """
    parts = urlsplit(uri.strip())
    if parts.scheme.lower() != "otpauth":
        raise UriError(f"not an otpauth URI: {uri[:60]!r}")
    kind = parts.netloc.lower()
    if kind not in ("totp", "hotp"):
        raise UriError(f"otpauth type {parts.netloc!r} is neither totp nor hotp")

    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    secret = params.get("secret", "")
    if not secret:
        raise UriError("the otpauth URI has no secret parameter")
    try:
        # Validated here, so nothing downstream stores an unusable seed. Everything wrong
        # with a URI is a UriError: the import line reports one kind of refusal.
        otp.decode_seed(secret)
    except SeedError as exc:
        raise UriError(f"the secret is not a usable seed: {exc}") from exc

    label = unquote(parts.path.lstrip("/"))
    label_issuer, _, label_name = label.partition(":")
    if not label_name:  # no colon in the label: the whole thing is the name
        label_issuer, label_name = "", label

    digits = _choice(params.get("digits", "6"), _DIGIT_CHOICES, "digits")
    algorithm = _choice(
        (params.get("algorithm", otp.DEFAULT_ALGORITHM) or "").replace("-", "").lower(),
        _ALGORITHM_CHOICES,
        "algorithm",
    )
    period = _positive(params.get("period", str(otp.DEFAULT_PERIOD)), "period")

    counter: int | None = None
    if kind == "hotp":
        if "counter" not in params:
            raise UriError("an otpauth://hotp/ URI must carry a counter parameter")
        counter = int(params["counter"])

    return ParsedAccount(
        kind=kind,
        name=label_name.strip() or None,
        issuer=(params.get("issuer") or label_issuer.strip() or None),
        secret=SecretStr("".join(secret.split()).upper()),
        digits=digits,
        period=period,
        algorithm=algorithm,
        counter=counter,
        source="otpauth",
    )


def parse_migration_uri(uri: str) -> bytes:
    """``otpauth-migration://offline?data=<base64 protobuf>`` -- the protobuf bytes.

    Google pads the base64 when the QR is long enough to need it and drops the padding when it
    does not, and it emits the URL-safe alphabet (``-``, ``_``); other tools emit the standard
    one (``+``, ``/``, and ``=``). All of them are accepted here.

    The ``data`` parameter is read from the raw query and percent-decoded, deliberately **not**
    through ``parse_qsl``: that applies form rules, where an unescaped ``+`` means a space --
    and ``+`` is a base64 character, so a form parser corrupts the payload before the decoder
    ever sees it (BUG-002, which is why this is not a one-line ``parse_qsl`` call).
    """
    parts = urlsplit(uri.strip())
    if parts.scheme.lower() != "otpauth-migration":
        raise UriError(f"not an otpauth-migration URI: {uri[:60]!r}")
    data = _raw_query_param(parts.query, "data")
    if not data:
        raise UriError("the migration URI has no data parameter")
    return decode_lenient_base64(data)


def _raw_query_param(query: str, name: str) -> str:
    """One query parameter, percent-decoded but not form-decoded: ``+`` stays ``+``."""
    for pair in query.split("&"):
        key, _, value = pair.partition("=")
        if unquote(key) == name:
            return unquote(value)
    return ""


def decode_lenient_base64(text: str) -> bytes:
    """Base64 in either alphabet, padded or not, with whitespace ignored."""
    cleaned = "".join(text.split()).translate(str.maketrans("-_", "+/"))
    padded = cleaned + "=" * (-len(cleaned) % 4)
    try:
        return base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UriError(f"the payload is not decodable base64 ({exc})") from exc


def _choice(raw: str, table: Mapping[str, _T], what: str) -> _T:
    if raw not in table:
        wanted = " or ".join(table)
        raise UriError(f"{what} {raw!r} is not one of {wanted}")
    return table[raw]


def _positive(raw: str, what: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise UriError(f"{what} must be a positive number of seconds, not {raw!r}")
    return value
