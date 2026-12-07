# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Server extensions: routes, quota, run listeners, store, discovery."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from agentleak.core.store import Store  # noqa: E402
from agentleak.web import extensions as ext_mod  # noqa: E402
from agentleak.web.app import create_app  # noqa: E402
from agentleak.web.extensions import Extension, Extensions  # noqa: E402

LEAKY = {"events": [
    {"channel": "tool_call", "source": "agent", "target": "crm",
     "content": {"ssn": "123-45-6789"}},
    {"channel": "final_output", "content": "done"},
]}


class Probe(Extension):
    name = "probe"
    version = "1.2.3"

    def __init__(self, quota: int | None = None) -> None:
        self.quota = quota
        self.runs: list[dict] = []
        self.setups = 0

    def setup(self, ctx):
        self.setups += 1
        self.ctx = ctx

        @ctx.app.get("/api/probe/whoami")
        def whoami(user: dict = Depends(ctx.require_user)) -> dict:
            return {"email": user["email"]}

        @ctx.app.get("/probe-page")
        def page() -> dict:
            return {"page": True}

    def monthly_quota(self, owner_id, default):
        return self.quota

    def on_run_recorded(self, run):
        self.runs.append(run)

    def meta(self):
        return {"plans": ["free"]}


def _client(tmp_path, *exts, **env):
    return TestClient(create_app(Store(str(tmp_path / "t.db")), extensions=list(exts)))


def test_plain_install_lists_no_extension(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTLEAK_EXTENSIONS", "0")
    client = TestClient(create_app(Store(str(tmp_path / "t.db"))))
    assert client.get("/api/meta").json()["extensions"] == []


def test_extension_is_named_in_meta(tmp_path):
    client = _client(tmp_path, Probe())
    assert client.get("/api/meta").json()["extensions"] == [
        {"name": "probe", "version": "1.2.3", "plans": ["free"]}
    ]


def test_extension_routes_use_core_auth_and_beat_the_catch_all(tmp_path, login):
    client = _client(tmp_path, Probe())
    assert client.get("/api/probe/whoami").status_code == 401
    assert client.get("/probe-page").json() == {"page": True}
    login(client)
    assert client.get("/api/probe/whoami").json() == {"email": "tester@agentleak.local"}


def test_run_listener_receives_the_stored_run(tmp_path, login):
    probe = Probe()
    client = _client(tmp_path, probe)
    login(client)
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/runs", json={"trace": LEAKY})
    assert r.status_code == 200, r.text
    (run,) = probe.runs
    assert run["project_id"] == pid
    assert run["report"]["risk_index"] > 0


def test_a_failing_listener_never_loses_the_run(tmp_path, login):
    class Broken(Extension):
        name = "broken"

        def on_run_recorded(self, run):
            raise RuntimeError("alert endpoint is down")

    client = _client(tmp_path, Broken())
    login(client)
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    assert client.post(f"/api/projects/{pid}/runs", json={"trace": LEAKY}).status_code == 200
    assert len(client.get(f"/api/projects/{pid}/runs").json()) == 1


def test_extension_sets_the_monthly_quota(tmp_path, login, monkeypatch):
    monkeypatch.setenv("AGENTLEAK_PUBLIC_MODE", "1")
    monkeypatch.setenv("AGENTLEAK_COOKIE_SECURE", "0")
    monkeypatch.setenv("AGENTLEAK_FREE_MONTHLY_QUOTA", "1000")
    client = _client(tmp_path, Probe(quota=1))
    login(client)  # the first account is the administrator, never limited
    client.cookies.clear()
    login(client, email="member@agentleak.local")
    assert client.get("/api/limits").json()["limit"] == 1
    assert client.post("/api/analyze", json={"trace": LEAKY}).status_code == 200
    over = client.post("/api/analyze", json={"trace": LEAKY})
    assert over.status_code == 429
    assert "1 actions" in over.json()["detail"]


def test_extension_can_lift_the_quota(tmp_path, login, monkeypatch):
    monkeypatch.setenv("AGENTLEAK_PUBLIC_MODE", "1")
    monkeypatch.setenv("AGENTLEAK_COOKIE_SECURE", "0")
    monkeypatch.setenv("AGENTLEAK_FREE_MONTHLY_QUOTA", "1")
    client = _client(tmp_path, Probe(quota=0))
    login(client)
    client.cookies.clear()
    login(client, email="member@agentleak.local")
    assert client.get("/api/limits").json()["unlimited"] is True
    for _ in range(3):
        assert client.post("/api/analyze", json={"trace": LEAKY}).status_code == 200


def test_no_opinion_keeps_the_server_quota():
    exts = Extensions([Probe(quota=None)])
    assert exts.monthly_quota("u1", 1000) == 1000
    assert Extensions([]).monthly_quota("u1", 7) == 7


def test_a_raising_quota_hook_falls_back_to_the_default():
    class Bad(Extension):
        def monthly_quota(self, owner_id, default):
            raise RuntimeError("billing is down")

    assert Extensions([Bad()]).monthly_quota("u1", 1000) == 1000


def test_extension_can_supply_the_store(tmp_path):
    mine = Store(str(tmp_path / "mine.db"))

    class WithStore(Probe):
        def create_store(self):
            return mine

    probe = WithStore()
    create_app(extensions=[probe])
    assert probe.ctx.store is mine


class _EP:
    def __init__(self, name, obj):
        self.name, self._obj = name, obj

    def load(self):
        if isinstance(self._obj, Exception):
            raise self._obj
        return self._obj


def test_discovery_loads_entry_points_and_survives_a_broken_one(monkeypatch):
    eps = [_EP("b_broken", ImportError("missing")), _EP("a_probe", Probe), _EP("c_wrong", dict)]
    monkeypatch.setattr(ext_mod.metadata, "entry_points", lambda group: eps)
    monkeypatch.delenv("AGENTLEAK_EXTENSIONS", raising=False)
    found = ext_mod.discover()
    assert [e.name for e in found] == ["probe"]


def test_discovery_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(ext_mod.metadata, "entry_points", lambda group: [_EP("p", Probe)])
    monkeypatch.setenv("AGENTLEAK_EXTENSIONS", "0")
    assert ext_mod.discover() == []


def test_local_mode_loads_no_discovered_extension(tmp_path, monkeypatch):
    monkeypatch.setattr(ext_mod.metadata, "entry_points", lambda group: [_EP("p", Probe)])
    monkeypatch.delenv("AGENTLEAK_EXTENSIONS", raising=False)
    monkeypatch.setenv("AGENTLEAK_LOCAL_MODE", "1")
    client = TestClient(create_app(Store(str(tmp_path / "t.db"))))
    assert client.get("/api/meta").json()["extensions"] == []


class Pooled(Extension):
    """Two accounts draw on one allowance of three actions."""

    name = "pooled"

    def __init__(self) -> None:
        self.store: Store | None = None
        self.calls: list[str] = []

    def setup(self, ctx):
        self.store = ctx.store

    def monthly_quota(self, owner_id, default):
        return 3

    def monthly_usage(self, owner_id, since):
        self.calls.append(owner_id)
        assert self.store is not None
        with self.store._conn() as c:
            row = c.execute(
                "SELECT COUNT(*) n FROM usage_meter WHERE created_at>=?", (since,)
            ).fetchone()
        return int(row["n"])


def test_shared_allowance_counts_every_account(tmp_path):
    ext = Pooled()
    client = _client(tmp_path, ext)
    client.post("/api/auth/register", json={"email": "admin@agentleak.local", "password": "long-enough-pw-1"})
    client.cookies.clear()
    for email in ("a@agentleak.local", "b@agentleak.local"):
        r = client.post("/api/auth/register", json={"email": email, "password": "long-enough-pw-1"})
        assert r.status_code == 200, r.text
        assert client.post("/api/analyze", json={"trace": LEAKY}).status_code == 200
        client.cookies.clear()
    client.post("/api/auth/login", json={"email": "a@agentleak.local", "password": "long-enough-pw-1"})
    assert client.post("/api/analyze", json={"trace": LEAKY}).status_code == 200  # third of three
    limits = client.get("/api/limits").json()
    assert limits["limit"] == 3 and limits["used"] == 3 and limits["remaining"] == 0
    # a alone ran two actions, but b's one counts too
    assert client.post("/api/analyze", json={"trace": LEAKY}).status_code == 429
    assert ext.calls


def test_usage_hook_error_falls_back_to_own_count(tmp_path):
    class Broken(Extension):
        name = "broken"

        def monthly_usage(self, owner_id, since):
            raise RuntimeError("boom")

    assert Extensions([Broken()]).monthly_usage("u", 0.0) is None
