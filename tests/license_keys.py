"""License keys for tests, signed with a key pair made when the tests run. app/ can sign none."""

from __future__ import annotations

import base64
import json
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

_US = Ed25519PrivateKey.generate()
_STRANGER = Ed25519PrivateKey.generate()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _signed(prefix: str, payload: dict[str, Any], by: Ed25519PrivateKey = _US) -> str:
    text = prefix + _b64(json.dumps({"kid": "kunit", **payload}).encode())
    return f"{text}.{_b64(by.sign(text.encode()))}"


def id_of(n: int) -> str:
    return f"VMF-TEST-{n:04d}"


def key_for(n: int, *, stranger: bool = False, **over: Any) -> str:
    """Key number ``n``: a higher one is newer. Its only line is for another app."""
    payload = {
        "key_id": id_of(n),
        "seq": n,
        "firm": {"id": "firm_TEST", "name": f"Example CPA {n} LLC"},
        "issued": "2026-12-20",
        "entitlements": [
            {"product": "qms", "level": "pro", "major": 1, "free_majors_until": "2020-01-01"}
        ],
        **over,
    }
    return _signed("VMF1.", payload, _STRANGER if stranger else _US)


SIGNING_KEYS = {"kunit": _b64(_US.public_key().public_bytes_raw())}


def canceled(*numbers: int) -> str:
    return _signed(
        "VMFR1.", {"issued": "2026-12-21", "seq": 1, "key_ids": [id_of(n) for n in numbers]}
    )
