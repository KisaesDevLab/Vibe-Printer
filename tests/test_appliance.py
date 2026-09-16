"""Behaviour the Vibe Appliance (and any other orchestrator that owns ingress) relies on.

- VIBE_PRINT_MANAGED_INGRESS=true disables the in-app cloudflared tunnel entirely.
- `/` redirects to the admin UI with a relative Location (correct behind any proxy).
- X-Forwarded-Proto is honoured from a trusted proxy peer only, so absolute redirects behind a
  TLS-terminating proxy point at https:// — while an untrusted peer cannot influence it.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


def _make_client(tmp_path, monkeypatch, *, env: dict[str, str], peer: str = "testclient"):
    monkeypatch.setenv("VIBE_PRINT_SECRET", "test-secret")
    monkeypatch.setenv("VIBE_PRINT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIBE_PRINT_WORKER_POLL_SECONDS", "0.05")
    monkeypatch.setenv("VIBE_PRINT_LOAD_DEFAULTS", "0")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from app.settings import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    c = TestClient(create_app(), client=(peer, 50000))
    c.headers.update({"Authorization": "Bearer test-secret"})
    return c


@pytest.fixture()
def managed(tmp_path, monkeypatch) -> Iterator[TestClient]:
    with _make_client(tmp_path, monkeypatch, env={"VIBE_PRINT_MANAGED_INGRESS": "true"}) as c:
        yield c


# --------------------------------------------------------------------------- managed ingress
def test_managed_ingress_reported_and_tunnel_never_enabled(managed):
    r = managed.get("/v1/admin/remote").json()
    assert r["managed_ingress"] is True
    assert r["tunnel_enabled"] is False
    assert r["tunnel_status"]["running"] is False


def test_managed_ingress_refuses_tunnel_start(managed, monkeypatch):
    monkeypatch.setattr("app.tunnel._quick_argv", lambda b, u, m: SLEEP)
    r = managed.post("/v1/admin/remote/tunnel/start", json={"mode": "quick"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"
    assert "VIBE_PRINT_MANAGED_INGRESS" in r.json()["error"]["message"]
    assert managed.get("/v1/admin/remote").json()["tunnel_status"]["running"] is False


def test_managed_ingress_never_stores_a_tunnel_token(managed):
    managed.put(
        "/v1/admin/remote",
        json={"mode": "cloudflare", "tunnel_token": "tok", "tunnel_enabled": True},
    )
    r = managed.get("/v1/admin/remote").json()
    assert r["tunnel_token_set"] is False
    assert r["tunnel_enabled"] is False
    # Display-only fields still work — the orchestrator's hostname can be shown.
    managed.put("/v1/admin/remote", json={"mode": "cloudflare", "hostname": "print.example.com"})
    assert managed.get("/v1/admin/remote").json()["hostname"] == "print.example.com"


async def test_managed_ingress_skips_tunnel_autostart():
    from app.main import _autostart_tunnel

    started: list[str] = []

    class FakeTunnel:
        async def start(self, **kw):  # pragma: no cover - must not be reached
            started.append("start")

    ctx = SimpleNamespace(settings=SimpleNamespace(managed_ingress=True), tunnel=FakeTunnel())
    await _autostart_tunnel(ctx)
    assert started == []


def test_unmanaged_default_keeps_tunnel_available(client, monkeypatch):
    # Regression guard: the default (standalone appliance) still allows the managed tunnel.
    assert client.get("/v1/admin/remote").json()["managed_ingress"] is False
    monkeypatch.setattr("app.tunnel._quick_argv", lambda b, u, m: SLEEP)
    assert client.post("/v1/admin/remote/tunnel/start", json={"mode": "quick"}).status_code == 200
    client.post("/v1/admin/remote/tunnel/stop")


# --------------------------------------------------------------------------- root redirect
def test_root_redirects_to_admin_ui_relatively(client):
    r = client.get("/", headers={"Authorization": ""}, follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "/admin/"


# --------------------------------------------------------------------------- forwarded proto
def _static(tmp_path, monkeypatch):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>ui</title>", encoding="utf-8")
    monkeypatch.setattr("app.main.STATIC_DIR", static)


def test_forwarded_proto_honoured_from_trusted_proxy(tmp_path, monkeypatch):
    _static(tmp_path, monkeypatch)
    env = {"VIBE_PRINT_TRUSTED_PROXIES": '["10.0.0.0/8"]'}
    with _make_client(tmp_path, monkeypatch, env=env, peer="10.1.2.3") as c:
        # /admin (no slash) -> StaticFiles emits an absolute redirect built from the scheme.
        r = c.get("/admin", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
        assert r.status_code in (301, 307, 308)
        assert r.headers["location"].startswith("https://")
        # Real-IP resolution still keys off the peer + XFF, unchanged.
        assert c.get("/v1/printers", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 200


def test_forwarded_proto_ignored_from_untrusted_peer(tmp_path, monkeypatch):
    _static(tmp_path, monkeypatch)
    env = {"VIBE_PRINT_TRUSTED_PROXIES": '["10.0.0.0/8"]'}
    with _make_client(tmp_path, monkeypatch, env=env, peer="192.0.2.7") as c:
        r = c.get("/admin", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
        assert r.status_code in (301, 307, 308)
        assert r.headers["location"].startswith("http://")
