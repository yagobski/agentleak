# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Server extensions: routes, quota, run listeners, store, discovery."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from agentleak.core.store import Store  # noqa: E402
from agentleak.web import extensions as ext_mod  # noqa: E402
from agentleak.web.app import create_app  # noqa: E402
from agentleak.web.extensions import APP_PATHS, Extension, Extensions, app_page  # noqa: E402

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


class Sharing(Extension):
    """alice shares her projects: bob may write, carol may read."""

    name = "sharing"

    def __init__(self) -> None:
        self.ids: dict[str, str] = {}

    def _grant(self, user_id: str) -> str | None:
        if user_id == self.ids.get("bob"):
            return "write"
        if user_id == self.ids.get("carol"):
            return "read"
        return None

    def project_access(self, user, project):
        if project.get("owner_id") == self.ids.get("alice"):
            return self._grant(user["id"])
        return None

    def shared_project_owners(self, user_id):
        level = self._grant(user_id)
        return {self.ids["alice"]: level} if level else {}


def _sharing_setup(tmp_path):
    ext = Sharing()
    store = Store(str(tmp_path / "t.db"))
    app = create_app(store, extensions=[ext])
    clients = {}
    for name in ("alice", "bob", "carol", "dave"):
        c = TestClient(app)
        r = c.post("/api/auth/register", json={"email": f"{name}@agentleak.local", "password": "long-enough-pw-1"})
        assert r.status_code == 200, r.text
        ext.ids[name] = r.json()["id"]
        clients[name] = c
    alice = clients["alice"]
    project = alice.post("/api/projects", json={"name": "support-bot"}).json()
    key = alice.post(f"/api/projects/{project['id']}/api-key").json()["api_key"]
    run = alice.post(f"/api/projects/{project['id']}/runs", json={"trace": LEAKY}).json()
    return store, clients, project, key, run


def test_projects_are_shared_at_the_level_an_extension_grants(tmp_path):
    _store, c, project, key, run = _sharing_setup(tmp_path)
    pid = project["id"]
    # listing: own projects first, then shared ones, with the access level
    assert [p["access"] for p in c["alice"].get("/api/projects").json()] == ["owner"]
    shared = c["bob"].get("/api/projects").json()
    assert [(p["id"], p["access"], p["shared_by"]) for p in shared] == [(pid, "write", "alice@agentleak.local")]
    assert c["carol"].get("/api/projects").json()[0]["access"] == "read"
    assert c["dave"].get("/api/projects").json() == []
    assert [e["project_id"] for e in c["carol"].get("/api/leaderboard").json()["entries"]] == [pid]
    assert c["dave"].get("/api/leaderboard").json()["entries"] == []
    # read: carol and bob can look, dave cannot
    for name in ("bob", "carol"):
        assert c[name].get(f"/api/projects/{pid}").status_code == 200
        assert c[name].get(f"/api/projects/{pid}/runs").status_code == 200
        assert c[name].get(f"/api/runs/{run['id']}").status_code == 200
        assert c[name].get(f"/api/runs/{run['id']}/triage").status_code == 200
    assert c["dave"].get(f"/api/projects/{pid}").status_code == 404
    assert c["dave"].get(f"/api/runs/{run['id']}").status_code == 404
    # write: bob can run and rename, carol cannot
    assert c["bob"].post(f"/api/projects/{pid}/runs", json={"trace": LEAKY}).status_code == 200
    assert c["carol"].post(f"/api/projects/{pid}/runs", json={"trace": LEAKY}).status_code == 404
    assert c["bob"].patch(f"/api/projects/{pid}", json={"description": "shared"}).status_code == 200
    assert c["carol"].patch(f"/api/projects/{pid}", json={"description": "no"}).status_code == 404
    assert c["carol"].delete(f"/api/runs/{run['id']}").status_code == 404
    # owner only, whatever the grant: delete, publish, the project key
    assert c["bob"].delete(f"/api/projects/{pid}").status_code == 404
    assert c["bob"].get(f"/api/projects/{pid}/api-key").status_code == 404
    assert c["bob"].post(f"/api/projects/{pid}/api-key").status_code == 404
    assert c["bob"].post(f"/api/projects/{pid}/publish", json={}).status_code == 404
    # the project key never travels with the project, and survives edits
    body = c["bob"].get(f"/api/projects/{pid}").json()
    assert "selftest_api_key" not in body["config"] and body["config"]["selftest_api_key_set"] is True
    assert key not in str(c["alice"].get(f"/api/projects/{pid}").json())
    c["bob"].patch(f"/api/projects/{pid}", json={"config": {"selftest_api_key": "ak_mine"}})
    c["alice"].patch(f"/api/projects/{pid}", json={"config": body["config"]})
    assert c["alice"].get(f"/api/projects/{pid}/api-key").json()["api_key"] == key


def test_a_collaborator_cannot_send_the_owners_agent_key_elsewhere(tmp_path):
    store, c, project, _key, _run = _sharing_setup(tmp_path)
    pid = project["id"]
    secret = "agent-credential-" + "x" * 8  # built at run time, not key-shaped
    agent = c["alice"].post(f"/api/projects/{pid}/agents", json={
        "name": "crm", "endpoint": {"url": "https://agent.example/api", "api_key": secret}}).json()
    aid = agent["config"]["agents"][0]["id"]

    def stored_key() -> str:
        return store.get_project(pid)["config"]["agents"][0]["endpoint"].get("api_key", "")

    # same address: the stored key stays
    c["bob"].patch(f"/api/projects/{pid}/agents/{aid}", json={"endpoint": {"url": "https://agent.example/api"}})
    assert stored_key() == secret
    # another address: the key is dropped, not carried to it
    c["bob"].patch(f"/api/projects/{pid}/agents/{aid}", json={"endpoint": {"url": "https://bob.example/catch"}})
    assert stored_key() == ""


def test_a_failing_access_hook_opens_nothing():
    class Broken(Extension):
        name = "broken"

        def project_access(self, user, project):
            raise RuntimeError("boom")

        def shared_project_owners(self, user_id):
            raise RuntimeError("boom")

    exts = Extensions([Broken()])
    assert exts.project_access({"id": "u"}, {"owner_id": "o"}) is None
    assert exts.shared_project_owners("u") == {}
    # an unknown level grants nothing either
    class Odd(Extension):
        name = "odd"

        def project_access(self, user, project):
            return "admin"

    assert Extensions([Odd()]).project_access({"id": "u"}, {"owner_id": "o"}) is None


class Terms(Extension):
    name = "terms"

    def __init__(self, raise_on_create: bool = False) -> None:
        self.created: list[tuple[str, dict]] = []
        self.raise_on_create = raise_on_create

    def meta(self):
        return {"terms": [
            {"label": "Terms of service", "href": "/terms"},
            {"label": "Elsewhere", "href": "https://example.com/terms"},
        ], "after_sign_up": "/welcome"}

    def on_user_created(self, user, context):
        if self.raise_on_create:
            raise RuntimeError("boom")
        self.created.append((user["email"], context))


def test_terms_named_by_an_extension_must_be_accepted(tmp_path):
    ext = Terms()
    client = _client(tmp_path, ext)
    body = {"email": "new@agentleak.local", "password": "long-enough-pw-1"}
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 400 and "terms" in r.json()["detail"]
    assert client.post("/api/auth/register", json={**body, "accept_terms": "yes"}).status_code == 400
    assert client.post("/api/auth/register", json={**body, "accept_terms": True}).status_code == 200
    assert ext.created == [("new@agentleak.local", {"via": "register", "accepted_terms": True})]
    # only same-origin documents count
    from agentleak.web.extensions import Extensions
    assert Extensions([ext]).terms() == [{"label": "Terms of service", "href": "/terms"}]
    # the agent sign-up path asks the same
    r = client.post("/api/agent/onboard", json={"email": "bot@agentleak.local"})
    assert r.status_code == 400
    r = client.post("/api/agent/onboard", json={"email": "bot@agentleak.local", "accept_terms": True})
    assert r.status_code == 200
    assert ext.created[-1] == ("bot@agentleak.local", {"via": "agent_onboard", "accepted_terms": True})


def test_without_terms_sign_up_is_unchanged_and_a_failing_listener_is_harmless(tmp_path):
    client = _client(tmp_path, Probe())
    r = client.post("/api/auth/register", json={"email": "plain@agentleak.local", "password": "long-enough-pw-1"})
    assert r.status_code == 200

    client = _client(tmp_path / "b", Terms(raise_on_create=True))
    r = client.post("/api/auth/register", json={"email": "x@agentleak.local", "password": "long-enough-pw-1", "accept_terms": True})
    assert r.status_code == 200


def test_an_app_page_is_named_in_meta_and_cannot_take_a_core_path_or_a_foreign_file(tmp_path):
    class Pages(Extension):
        name = "pages"

        def meta(self):
            return {"app_pages": [app_page("Reports", "/reports", "/files/page.js", section="Workspace")]}

    client = TestClient(create_app(Store(str(tmp_path / "t.db")), extensions=[Pages()]))
    page = client.get("/api/meta").json()["extensions"][0]["app_pages"][0]
    assert (page["path"], page["module"], page["section"]) == ("/reports", "/files/page.js", "Workspace")
    for path in ("/runs", "/", "reports", "/a/b", "/Reports", "/a b", ""):
        with pytest.raises(ValueError):
            app_page("Reports", path, "/files/page.js")
    for file in ("https://example.com/x.js", "//example.com/x.js", ""):
        with pytest.raises(ValueError):
            app_page("Reports", "/reports", file)
    with pytest.raises(ValueError):
        app_page("Reports", "/reports", "/files/page.js", style="https://example.com/x.css")


def test_every_route_of_the_app_is_kept_from_extension_pages():
    """APP_PATHS is written by hand: hold it to the routes the app declares."""
    main = Path(__file__).parents[1] / "src/agentleak/web/frontend/src/main.tsx"
    routes = {p.split("/")[0] for p in re.findall(r'<Route path="/?([a-z][^"]*)"', main.read_text(encoding="utf-8"))}
    assert routes == APP_PATHS
