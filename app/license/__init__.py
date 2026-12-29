""" "Licensed to <firm name>" (optional).

A license key is optional in this version: it only shows the firm's name at the foot of the menu,
and a key for any Vibe app will do. No feature depends on it: nothing else in the gateway may use
this package, and what a key covers is never looked at. Keys are checked on this machine alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..db import Database, utcnow_iso
from ..obs import get_logger
from . import shipped
from .vmf import LicenseError, load_public_key, newer_key, verify_key, verify_revocations

log = get_logger("license")

MAX_KEY_TEXT = 16 * 1024  # a key is under 6 KiB; anything much bigger is not one

_NOT_WHOLE = "This is not a whole license key. Copy all of it and try again."
# Why a key cannot be used, in words for whoever added it.
SAY = {
    "bad_prefix": "This is not a license key. A key starts with VMF1.",
    "bad_format": _NOT_WHOLE,
    "bad_base64": _NOT_WHOLE,
    "bad_json": _NOT_WHOLE,
    "bad_signature": _NOT_WHOLE,
    "unknown_kid": "This version does not know who signed this license key. "
    "Update the app and try again.",
    "bad_field": "This version cannot read this license key. Update the app and try again.",
    "revoked": "This license key was canceled. Use the newest key you were sent.",
}


@dataclass
class LicenseState:
    key: dict[str, Any] | None = None  # the key in use: the newest valid one
    source: str | None = None  # "saved" | "file"
    saved: bool = False  # whether a key is stored, good or not
    problems: list[str] = field(default_factory=list)

    def view(self) -> dict[str, Any]:
        return {
            "firm_name": self.key["firm"]["name"] if self.key else None,
            "key_id": self.key["key_id"] if self.key else None,
            "source": self.source,
            "saved": self.saved,
            "problems": self.problems,
        }


class Licensing:
    def __init__(self, db: Database, file: str) -> None:
        self.db = db
        self.file = file
        self.trusted = dict(shipped.SIGNING_KEYS)
        for signing_key in self.trusted.values():
            load_public_key(signing_key)  # a malformed one stops here, not at the first key checked
        self.canceled: frozenset[str] = frozenset()
        if shipped.REVOCATIONS:
            try:
                listed = verify_revocations(shipped.REVOCATIONS, self.trusted)
                self.canceled = frozenset(listed["key_ids"])
            except LicenseError as e:
                log.error("license_revocations_unusable", reason=e.reason)

    def check(self, text: str) -> dict[str, Any]:
        key = verify_key(text, self.trusted, self.canceled)
        try:
            key["firm"]["name"].encode()
        except UnicodeEncodeError:  # half a character: it can be neither shown nor sent
            raise LicenseError("bad_field") from None
        return key

    # --- the saved key ---
    def saved_text(self) -> str | None:
        # As bytes: a damaged row may hold no text, and is then an unreadable key, not an error.
        row = self.db.query_one("SELECT CAST(key_text AS BLOB) AS raw FROM license_key WHERE id=1")
        return bytes(row["raw"]).decode("utf-8", "replace") if row else None

    def save(self, text: str) -> None:
        self.db.execute(
            "INSERT INTO license_key(id,key_text,saved_at) VALUES (1,?,?) "
            "ON CONFLICT(id) DO UPDATE SET key_text=excluded.key_text, saved_at=excluded.saved_at",
            (text, utcnow_iso()),
        )

    def remove(self) -> None:
        self.db.execute("DELETE FROM license_key WHERE id=1")

    # --- the mounted file ---
    def _file_text(self) -> str | None:
        """Missing, not a file, too big or unreadable are all "no key"."""
        try:
            path = Path(self.file)
            if not path.is_file() or path.stat().st_size > MAX_KEY_TEXT:
                return None
            return path.read_text("utf-8-sig").strip() or None
        except (OSError, ValueError):
            return None

    def state(self) -> LicenseState:
        """Read and checked each time, so a changed file, an update or a restore needs no step."""
        state = LicenseState()
        text = self.saved_text()
        if text is not None:
            state.saved = True
            try:
                state.key, state.source = self.check(text), "saved"
            except LicenseError as e:
                state.problems.append(f"The saved key cannot be used. {SAY[e.reason]}")
        text = self._file_text()
        if text is not None:
            try:
                key = self.check(text)
                if state.key is None or newer_key(key, state.key):
                    state.key, state.source = key, "file"
            except LicenseError as e:
                state.problems.append(f"The key file on the server cannot be used. {SAY[e.reason]}")
        return state

    def licensed_to(self) -> str | None:
        """The firm's name, or None. Never raises: nothing else may fail because of a key."""
        try:
            key = self.state().key
            return key["firm"]["name"] if key else None
        except Exception as e:
            log.warning("license_unreadable", error=type(e).__name__)
            return None


def open_licensing(db: Database, file: str) -> Licensing | None:
    """None while the version ships no signing key, and also without `cryptography` or when a
    signing key is malformed."""
    if not shipped.SIGNING_KEYS:
        return None
    try:
        return Licensing(db, file)
    except Exception as e:
        log.warning("license_unavailable", error=type(e).__name__)
        return None
