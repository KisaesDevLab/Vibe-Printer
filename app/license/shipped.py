"""What this version knows about license keys. THIS is the one place a signing key is added, and it
takes a release: no variable, setting or file can add one.

Empty today, so the feature is asleep: no License card, no "Licensed to", no license endpoints, and
the key file is never read (tests/test_license.py asserts it).
"""

from __future__ import annotations

# Who may sign a license key: its name (`kid`) -> raw Ed25519 public key as base64url.
SIGNING_KEYS: dict[str, str] = {}

# The signed list of canceled keys ("VMFR1.…"), or None.
REVOCATIONS: str | None = None
