""" "Licensed to": asleep while the version ships no signing key (nothing differs for anyone), and
once awake a valid key shows the firm's name and does nothing else."""

from __future__ import annotations

import builtins
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from license_keys import SIGNING_KEYS, canceled, id_of, key_for

from app.license import SAY, Licensing, shipped

ADMIN = "/v1/admin/license"
DEVICE = "/v1/admin/device"
Start = Callable[..., Any]


@pytest.fixture()
def start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Start:
    """Start the app on the same data each time, as a version that does or doesn't check keys."""
    monkeypatch.setenv("VIBE_PRINT_SECRET", "test-secret")
    monkeypatch.setenv("VIBE_PRINT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIBE_PRINT_LOAD_DEFAULTS", "0")
    monkeypatch.setenv("VIBE_PRINT_LICENSE_FILE", str(tmp_path / "license.vmf"))

    @contextmanager
    def run(awake: bool = True, revocations: str | None = None) -> Iterator[TestClient]:
        monkeypatch.setattr(shipped, "SIGNING_KEYS", SIGNING_KEYS if awake else {})
        monkeypatch.setattr(shipped, "REVOCATIONS", revocations)
        from app.main import create_app
        from app.settings import get_settings

        get_settings.cache_clear()
        with TestClient(create_app()) as c:
            c.headers.update({"Authorization": "Bearer test-secret"})
            yield c

    return run


@pytest.fixture()
def key_file(tmp_path: Path) -> Path:
    return tmp_path / "license.vmf"


def name_of(client: TestClient) -> str | None:
    answer = client.get(DEVICE)
    assert answer.status_code == 200
    return answer.json()["licensed_to"]


def refused(client: TestClient, body: Any, status: int = 422) -> str:
    answer = client.put(ADMIN, json=body)
    assert answer.status_code == status, answer.text
    assert "VMF1.ey" not in answer.text
    return answer.json()["error"]["message"]


# ---------------------------------------------------------------- asleep, as this version is
def test_this_version_is_asleep() -> None:
    assert (shipped.SIGNING_KEYS, shipped.REVOCATIONS) == ({}, None)


def test_asleep_nothing_differs(
    start: Start, key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_file.write_text(key_for(2))
    with start() as client:
        assert client.put(ADMIN, json={"key": key_for(3)}).status_code == 200

    def boom(self: Licensing) -> None:
        raise AssertionError("the license module ran")

    monkeypatch.setattr(Licensing, "state", boom)
    monkeypatch.setattr(Licensing, "_file_text", boom)
    with start(awake=False) as client:
        assert set(client.get(DEVICE).json()) == {"name", "timezone", "config", "version"}
        for method in ("GET", "PUT", "DELETE"):
            here = client.request(method, ADMIN)
            nowhere = client.request(method, "/v1/admin/no-such-page")
            assert (here.status_code, here.json()) == (404, nowhere.json())


def test_asleep_the_api_description_has_no_license(start: Start) -> None:
    with start(awake=False) as client:
        assert "license" not in json.dumps(client.get("/openapi.json").json()).lower()


# ---------------------------------------------------------------- awake
def test_save_show_and_remove(start: Start) -> None:
    with start() as client:
        nothing = dict.fromkeys(("firm_name", "key_id", "source")) | {
            "saved": False,
            "problems": [],
        }
        assert client.get(ADMIN).json() == nothing
        assert name_of(client) is None
        saved = client.put(ADMIN, json={"key": f"  {key_for(1)}\n"})
        assert saved.json() == {
            "firm_name": "Example CPA 1 LLC",
            "key_id": id_of(1),
            "source": "saved",
            "saved": True,
            "problems": [],
        }
        assert "VMF1." not in saved.text + client.get(ADMIN).text + client.get(DEVICE).text
    with start() as client:  # kept over a restart
        assert name_of(client) == "Example CPA 1 LLC"
        # The Device page writes the whole device back. That neither fails nor touches the key.
        device = client.get(DEVICE).json()
        assert client.put(DEVICE, json={**device, "name": "Front desk"}).status_code == 200
        assert name_of(client) == "Example CPA 1 LLC"
        assert client.delete(ADMIN).json() == nothing
        assert name_of(client) is None
        assert client.delete(ADMIN).status_code == 200  # nothing to remove is fine


@pytest.mark.parametrize("lines", [[], [{"product": "something-new", "level": "gold"}]])
def test_what_the_key_covers_does_not_matter(start: Start, key_file: Path, lines: Any) -> None:
    key_file.write_text(key_for(1, entitlements=lines))
    with start() as client:
        assert name_of(client) == "Example CPA 1 LLC"


def test_the_newest_valid_key_wins_and_the_file_is_reread(start: Start, key_file: Path) -> None:
    with start(revocations=canceled(9)) as client:
        key_file.write_bytes(b"\xef\xbb\xbf" + key_for(3).encode() + b"\r\n")
        assert name_of(client) == "Example CPA 3 LLC"
        assert client.put(ADMIN, json={"key": key_for(4)}).status_code == 200
        assert name_of(client) == "Example CPA 4 LLC"
        key_file.write_text(key_for(5))
        assert client.get(ADMIN).json()["source"] == "file"
        key_file.write_text(key_for(1, issued="2027-01-05"))  # a later date beats a higher number
        assert name_of(client) == "Example CPA 1 LLC"
        key_file.write_text(key_for(9))  # newest, but canceled
        assert name_of(client) == "Example CPA 4 LLC"
        key_file.write_text("x" * 20_000)
        assert name_of(client) == "Example CPA 4 LLC"
        key_file.unlink()
        key_file.mkdir()  # what Docker makes of a file that is not there
        assert client.get(ADMIN).json()["problems"] == []


def test_bad_keys_are_refused_in_plain_words(start: Start, key_file: Path) -> None:
    with start(revocations=canceled(9)) as client:
        assert client.put(ADMIN, json={"key": key_for(5)}).status_code == 200
        assert refused(client, {"key": "hello"}) == SAY["bad_prefix"]
        assert refused(client, {"key": key_for(6)[:-5]}) == SAY["bad_signature"]
        assert refused(client, {"key": key_for(6, stranger=True)}) == SAY["bad_signature"]
        assert refused(client, {"key": key_for(6, kid="someone")}) == SAY["unknown_kid"]
        assert refused(client, {"key": key_for(6, issued="soon")}) == SAY["bad_field"]
        assert refused(client, {"key": key_for(9)}) == SAY["revoked"]
        assert f"not newer than the one in use ({id_of(5)})" in refused(
            client, {"key": key_for(4)}, 409
        )
        assert client.put(ADMIN, json={"key": key_for(5)}).status_code == 200  # the same again
        key_file.write_text(key_for(8))
        assert f"key file on the server ({id_of(8)})" in refused(client, {"key": key_for(7)}, 409)
        for body in ({}, [], "x", {"key": 5}, {"key": " "}, {"key": key_for(6), "more": 1}):
            assert refused(client, body).startswith("Paste a license key")
        assert refused(client, {"key": "x" * 16_385}).startswith("Paste a license key")
        key_file.unlink()
        assert name_of(client) == "Example CPA 5 LLC"


def test_a_key_canceled_later_only_loses_the_name(start: Start, key_file: Path) -> None:
    with start() as client:
        client.put(ADMIN, json={"key": key_for(1)})
    key_file.write_text("not a key")
    with start(revocations=canceled(1)) as client:
        assert name_of(client) is None
        view = client.get(ADMIN).json()
        assert (view["firm_name"], view["saved"]) == (None, True)
        assert view["problems"] == [
            f"The saved key cannot be used. {SAY['revoked']}",
            f"The key file on the server cannot be used. {SAY['bad_prefix']}",
        ]
        assert client.delete(ADMIN).json()["saved"] is False


def test_only_with_the_secret(start: Start, key_file: Path) -> None:
    key_file.write_text(key_for(1))
    with start() as client:
        for method in ("GET", "PUT", "DELETE"):
            answer = client.request(method, ADMIN, headers={"Authorization": ""})
            assert answer.status_code == 401
        for path in ("/healthz", "/readyz", "/metrics", DEVICE, "/v1/version"):
            assert "Example CPA" not in client.get(path, headers={"Authorization": ""}).text


def test_the_key_text_is_only_in_the_database(
    start: Start, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = key_for(7)
    with start() as client:
        client.put(ADMIN, json={"key": key})
        shown = [client.get("/v1/admin/audit/config"), client.post("/v1/admin/config/export")]
        assert [r.status_code for r in shown] == [200] * 2
        client.delete(ADMIN)
        rows = client.get("/v1/admin/audit/config").json()
        assert client.get("/v1/admin/audit/verify").json()["config_audit"]["valid"] is True
    out = capsys.readouterr()
    everything = out.out + out.err + "".join(r.text for r in shown) + json.dumps(rows)
    assert key[:40] not in everything
    assert "Example CPA" not in everything
    assert {(r["entity"], r["entity_id"], r["action"]) for r in rows} == {
        ("license", id_of(7), "update"),
        ("license", id_of(7), "delete"),
    }


# ---------------------------------------------------------------- failures stay here
def test_without_cryptography_there_is_no_name_and_no_error(
    start: Start, key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_file.write_text(key_for(1))
    real = builtins.__import__

    def no_crypto(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("cryptography"):
            raise ModuleNotFoundError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_crypto)
    with start() as client:
        assert "licensed_to" not in client.get(DEVICE).json()
        assert client.get(ADMIN).status_code == 404
        assert client.get("/v1/printers").status_code == 200


@pytest.mark.parametrize("name", ["Example \ud800 LLC", "\udfff"])
def test_a_firm_name_with_half_a_character_is_no_name(
    start: Start, key_file: Path, name: str
) -> None:
    key = key_for(3, firm={"id": "firm_TEST", "name": name})
    key_file.write_text(key)
    with start() as client:
        assert name_of(client) is None
        view = client.get(ADMIN)
        assert (view.status_code, view.json()["firm_name"]) == (200, None)
        assert view.json()["problems"] == [
            f"The key file on the server cannot be used. {SAY['bad_field']}"
        ]
        assert refused(client, {"key": key}) == SAY["bad_field"]
        # It stands in nobody's way, though it is the newer key.
        assert client.put(ADMIN, json={"key": key_for(1)}).status_code == 200
        assert name_of(client) == "Example CPA 1 LLC"


@pytest.mark.parametrize("junk", ["x'ff00fe'", "CAST(x'ff00fe' AS TEXT)", "x''", "42"])
@pytest.mark.parametrize("repair", ["DELETE", "PUT"])
def test_a_damaged_saved_key_is_unreadable_and_can_be_repaired(
    start: Start, tmp_path: Path, junk: str, repair: str
) -> None:
    with start() as client:
        client.put(ADMIN, json={"key": key_for(1)})
        with sqlite3.connect(tmp_path / "data" / "vibe-print.sqlite") as raw:
            assert raw.execute(f"UPDATE license_key SET key_text = {junk}").rowcount == 1
        raw.close()
        assert name_of(client) is None
        view = client.get(ADMIN)
        assert (view.status_code, view.json()["saved"]) == (200, True)
        assert view.json()["problems"] == [f"The saved key cannot be used. {SAY['bad_prefix']}"]
        if repair == "DELETE":
            assert client.delete(ADMIN).json()["saved"] is False
            rows = client.get("/v1/admin/audit/config").json()
            assert ("unreadable", "delete") in {(r["entity_id"], r["action"]) for r in rows}
        else:
            assert client.put(ADMIN, json={"key": key_for(1)}).json()["problems"] == []
            assert name_of(client) == "Example CPA 1 LLC"


@pytest.mark.parametrize("bad", ["", "short", "not base64!", "A" * 44])
def test_a_malformed_signing_key_is_no_license_feature(
    start: Start, key_file: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    key_file.write_text(key_for(1))
    monkeypatch.setitem(SIGNING_KEYS, "other", bad)
    with start() as client:
        assert client.app.state.ctx.licensing is None
        assert "licensed_to" not in client.get(DEVICE).json()
        assert client.get(ADMIN).status_code == 404
        assert client.get("/v1/printers").status_code == 200


def test_a_failure_inside_is_caught(start: Start, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self: Licensing) -> str:
        raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(Licensing, "saved_text", boom)
    with start() as client:
        assert name_of(client) is None
        assert client.get("/v1/printers").status_code == 200


def test_a_broken_list_of_canceled_keys_is_left_out(start: Start, key_file: Path) -> None:
    key_file.write_text(key_for(1))
    with start(revocations="VMFR1.x.y") as client:
        assert name_of(client) == "Example CPA 1 LLC"
