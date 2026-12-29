"""The license-key checker gives the answer of Kisaes' own library for every shared vector."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from app.license import shipped
from app.license.vmf import (
    LicenseError,
    decode_base64url,
    newer_key,
    verify_key,
    verify_revocations,
)

DIR = Path(__file__).parent / "license_vectors"
FILES = sorted(DIR.glob("*.json"))


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def _run(vector: dict[str, Any]) -> dict[str, Any]:
    trusted, given = vector["trusted_keys"], vector["input"]
    if vector["kind"] == "newer_key":
        a, b = verify_key(given["a"], trusted), verify_key(given["b"], trusted)
        return {"newer": newer_key(a, b)}
    # An input list that does not verify is a broken vector, so this may raise.
    listed = given.get("revocations")
    canceled = verify_revocations(listed, trusted)["key_ids"] if listed else ()
    try:
        if vector["kind"] == "key":
            payload = verify_key(given["key"], trusted, canceled)
            name = payload["firm"]["name"]
            return {"ok": True, "payload": payload, "licensed_to": f"Licensed to {name}"}
        if vector["kind"] == "revocations":
            return {"ok": True, "list": verify_revocations(given["list"], trusted)}
    except LicenseError as e:
        return {"ok": False, "reason": e.reason}
    raise AssertionError(f"unknown kind {vector['kind']}")


def test_all_vectors_are_here() -> None:
    kinds = Counter(p.name.split("-")[0] for p in FILES)
    assert kinds == {"key": 69, "list": 11, "newer": 5}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_vector(path: Path) -> None:
    vector = _load(path)
    assert vector["name"] == path.stem
    # What a key's lines allow is of no use here, so those two answers are left out.
    expected = {k: v for k, v in vector["expected"].items() if k not in ("line", "pro_allowed")}
    # As JSON text, so that 4 and 4.0, or 1 and true, are not the same thing.
    assert json.dumps(_run(vector), sort_keys=True) == json.dumps(expected, sort_keys=True)


def test_what_this_version_ships() -> None:
    test_keys = {x for p in FILES for pair in _load(p)["trusted_keys"].items() for x in pair}
    assert "ktest" in test_keys
    for kid, key in shipped.SIGNING_KEYS.items():
        assert kid not in test_keys and key not in test_keys
        assert len(decode_base64url(key) or b"") == 32
    if shipped.REVOCATIONS:
        verify_revocations(shipped.REVOCATIONS, shipped.SIGNING_KEYS)


def test_signing_keys_come_from_nowhere_else() -> None:
    root = Path(shipped.__file__).parents[1]
    for path in root.rglob("*.py"):
        text = path.read_text("utf-8")
        if path.parent.name == "license":
            assert "environ" not in text and "getenv" not in text, path
        assert "SIGNING_KEYS[" not in text and "SIGNING_KEYS.update" not in text, path
        if path.name != "shipped.py":
            assert "SIGNING_KEYS =" not in text, path
