"""Offline checker for VibeMyFirm license keys (``VMF1.<payload>.<signature>``) and the signed lists
of canceled keys (``VMFR1.…``).

The signature is Ed25519 over the ASCII text ``<prefix><payload segment>``, checked by the
``cryptography`` package: nothing here implements a primitive. It must give the same answer as
Kisaes' own license library for every file in ``tests/license_vectors`` (copied from it 2026-12-27),
so the checks and their order are fixed: the first one that fails gives the reason.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Collection, Mapping
from datetime import date
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

KEY_PREFIX = "VMF1."
LIST_PREFIX = "VMFR1."
MAX_KEY_SEGMENT = 5460  # 4095 decoded bytes
MAX_LIST_SEGMENT = 1_398_102  # 1 MiB decoded
MAX_INT = 2**53 - 1

PRODUCTS = frozenset(
    {
        "mybooks",
        "trialbalance",
        "practice",
        "portal",
        "clientledger",
        "clientledger_tb",
        "qms",
    }
)
SEATLESS = frozenset({"portal", "qms"})
LEVELS = frozenset({"pro", "developer"})

# re.fullmatch with explicit ranges: `$` would allow a trailing newline and `\d` other digits.
_B64URL = re.compile(r"[A-Za-z0-9_-]*")
_KEY_ID = re.compile(r"VMF-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}")
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")

# The order of the Ed25519 group. A signature whose S is not below it is not in its one valid form.
_ED25519_L = 2**252 + 27742317777372353535851937790883648493


class LicenseError(Exception):
    """A key or list that cannot be used. ``reason`` is one of the fixed codes."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def decode_base64url(segment: str) -> bytes | None:
    """Strict base64url: no padding, no other characters, and only the one canonical spelling."""
    if not _B64URL.fullmatch(segment) or len(segment) % 4 == 1:
        return None
    raw = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    return raw if base64.urlsafe_b64encode(raw).rstrip(b"=").decode() == segment else None


def _no_constant(_: str) -> NoReturn:
    raise ValueError("NaN and Infinity are not JSON")


def load_public_key(public_key: str) -> Ed25519PublicKey:
    """A signer's raw public key as base64url. ValueError when it is not one."""
    # Imported here because `cryptography` is in the image but not in every development install.
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    return Ed25519PublicKey.from_public_bytes(decode_base64url(public_key) or b"")


def _verify_signature(public_key: str, signature: bytes, message: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature

    if len(signature) != 64 or int.from_bytes(signature[32:], "little") >= _ED25519_L:
        return False
    key = load_public_key(public_key)
    try:
        key.verify(signature, message)
    except InvalidSignature:
        return False
    return True


def _open(text: str, prefix: str, max_segment: int, trusted: Mapping[str, str]) -> dict[str, Any]:
    text = text.strip(" \t\r\n")
    if not text.startswith(prefix):
        raise LicenseError("bad_prefix")
    parts = text[len(prefix) :].split(".")
    if len(parts) != 2 or not all(parts):
        raise LicenseError("bad_format")
    payload_segment, signature_segment = parts
    if len(payload_segment.encode("utf-8", "surrogatepass")) > max_segment:
        raise LicenseError("bad_format")
    payload = decode_base64url(payload_segment)
    signature = decode_base64url(signature_segment)
    if payload is None or signature is None:
        raise LicenseError("bad_base64")
    try:
        obj = json.loads(payload.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise LicenseError("bad_json") from None
    if not isinstance(obj, dict):
        raise LicenseError("bad_json")
    kid = _str(obj.get("kid"))
    if kid not in trusted:
        raise LicenseError("unknown_kid")
    if not _verify_signature(trusted[kid], signature, (prefix + payload_segment).encode("ascii")):
        raise LicenseError("bad_signature")
    return obj


def _bad_field() -> NoReturn:
    raise LicenseError("bad_field")


def _str(value: Any) -> str:
    if not isinstance(value, str) or not value:
        _bad_field()
    return value


def _int(value: Any, minimum: int) -> int:
    """A whole JSON number: 4, 4.0 and 4e0 are the same value. True is not a number here."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if type(value) is not int or not minimum <= value <= MAX_INT:
        _bad_field()
    return value


def _date(value: Any) -> str:
    match = _DATE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        _bad_field()
    try:
        date(*(int(part) for part in match.groups()))
    except ValueError:
        _bad_field()
    return value


def _key_id(value: Any) -> str:
    if not isinstance(value, str) or not _KEY_ID.fullmatch(value):
        _bad_field()
    return value


def _list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        _bad_field()
    return value


def _line(raw: Any) -> dict[str, Any] | None:
    """One line of a key, or None for a product or level this version does not know."""
    if not isinstance(raw, dict):
        _bad_field()
    product, level = raw.get("product"), raw.get("level")
    if not isinstance(product, str) or not isinstance(level, str):
        _bad_field()
    if product not in PRODUCTS or level not in LEVELS:
        return None
    line: dict[str, Any] = {"product": product, "level": level}
    if level == "pro" and product not in SEATLESS:
        line["seats"] = _int(raw.get("seats"), 1)
    elif "seats" in raw:
        _bad_field()
    line["major"] = _int(raw.get("major"), 1)
    line["free_majors_until"] = _date(raw.get("free_majors_until"))
    return line


def verify_key(
    text: str, trusted: Mapping[str, str], canceled: Collection[str] = ()
) -> dict[str, Any]:
    """The checked payload of a key, or a LicenseError. ``trusted`` maps a signer's name (``kid``)
    to its raw public key as base64url; ``canceled`` holds key ids from ``verify_revocations``."""
    obj = _open(text, KEY_PREFIX, MAX_KEY_SEGMENT, trusted)
    firm = obj.get("firm")
    if not isinstance(firm, dict):
        _bad_field()
    payload = {
        "kid": obj["kid"],
        "key_id": _key_id(obj.get("key_id")),
        "seq": _int(obj.get("seq"), 0),
        "firm": {"id": _str(firm.get("id")), "name": _str(firm.get("name"))},
        "issued": _date(obj.get("issued")),
        "entitlements": [
            line for raw in _list(obj.get("entitlements")) if (line := _line(raw)) is not None
        ],
    }
    products = [line["product"] for line in payload["entitlements"]]
    if len(products) != len(set(products)):
        _bad_field()
    if payload["key_id"] in canceled:
        raise LicenseError("revoked")
    return payload


def verify_revocations(text: str, trusted: Mapping[str, str]) -> dict[str, Any]:
    """The checked list of canceled keys, or a LicenseError."""
    obj = _open(text, LIST_PREFIX, MAX_LIST_SEGMENT, trusted)
    return {
        "kid": obj["kid"],
        "issued": _date(obj.get("issued")),
        "seq": _int(obj.get("seq"), 0),
        "key_ids": [_key_id(key_id) for key_id in _list(obj.get("key_ids"))],
    }


def newer_key(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Strictly newer: a later issue date, or the same date and a higher sequence number."""
    return bool((a["issued"], a["seq"]) > (b["issued"], b["seq"]))
