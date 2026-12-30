# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""SDK client logic (HTTP layer mocked — no live server needed)."""

from __future__ import annotations

import pytest

from agentleak import Trace
from agentleak.client import AgentLeakClient, AgentLeakError


class FakeServer:
    def __init__(self) -> None:
        self.projects: list[dict] = []

    def request(self, method: str, path: str, body=None):
        if path == "/api/projects" and method == "GET":
            return list(self.projects)
        if path == "/api/projects" and method == "POST":
            p = {"id": f"proj_{len(self.projects)}", "name": body["name"], "agent_type": body.get("agent_type", "generic")}
            self.projects.append(p)
            return p
        if path.endswith("/runs") and method == "POST":
            return {"id": "run_1", "risk_index": 0.44, "verdict": "High risk", "report": body}
        raise AssertionError(f"unexpected {method} {path}")


@pytest.fixture()
def client(monkeypatch) -> AgentLeakClient:
    c = AgentLeakClient(base_url="http://test")  # project=None -> no network in __init__
    monkeypatch.setattr(c, "_request", FakeServer().request)
    return c


def test_ensure_project_get_or_create(client: AgentLeakClient):
    a = client.ensure_project("agent")
    b = client.ensure_project("agent")
    assert a["id"] == b["id"]  # second call reuses, doesn't duplicate
    assert client.create_project("other")["id"] != a["id"]


def test_submit_resolves_project_by_name(client: AgentLeakClient):
    trace = Trace(run_id="r")
    trace.add_event("tool_call", {"email": "a@b.com"})
    run = client.submit(trace, project="my-agent")
    assert run["verdict"] == "High risk"


def test_submit_without_project_raises(client: AgentLeakClient):
    with pytest.raises(AgentLeakError):
        client.submit(Trace(run_id="r"))


def test_trace_payload_accepts_trace_dict_and_json():
    assert AgentLeakClient._trace_payload(Trace(run_id="x"))["run_id"] == "x"
    assert AgentLeakClient._trace_payload({"a": 1}) == {"a": 1}
    assert AgentLeakClient._trace_payload('{"a": 1}') == {"a": 1}


def test_unreachable_server_raises_clean_error():
    c = AgentLeakClient(base_url="http://127.0.0.1:59999")  # nothing listening
    with pytest.raises(AgentLeakError):
        c.list_projects()


def test_init_with_project_creates_and_resolves(monkeypatch):
    server = FakeServer()
    monkeypatch.setattr(AgentLeakClient, "_request", lambda self, m, p, b=None: server.request(m, p, b))
    c = AgentLeakClient(project="bot", base_url="http://test")
    assert c._project_id is not None
    # submit with no explicit project uses the bound one
    run = c.submit(Trace(run_id="r"))
    assert run["id"] == "run_1"


def test_submit_capture_and_runs(client: AgentLeakClient, monkeypatch):
    client._project_id = "proj_0"
    monkeypatch.setattr(client, "_request", lambda m, p, b=None: [] if m == "GET" else {"id": "run_1"})

    class Cap:
        trace = Trace(run_id="r")

    assert client.submit_capture(Cap())["id"] == "run_1"
    assert client.runs() == []


def test_resolve_project_accepts_id(client: AgentLeakClient):
    assert client._resolve_project("proj_abc") == "proj_abc"  # id passthrough, no lookup


def test_request_http_error_parses_detail(monkeypatch):
    import io
    import urllib.error

    def boom(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "NF", {}, io.BytesIO(b'{"detail":"Project not found"}'))

    monkeypatch.setattr("agentleak.client.urllib.request.urlopen", boom)
    c = AgentLeakClient(base_url="http://test")
    with pytest.raises(AgentLeakError, match="Project not found"):
        c.list_projects()


def test_request_http_error_with_non_json_body_falls_back_to_raw_text(monkeypatch):
    """A 500 with an HTML/plain-text body (e.g. from a proxy) must still raise
    a clean AgentLeakError, not crash while trying to parse it as JSON."""
    import io
    import urllib.error

    def boom(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 500, "ISE", {}, io.BytesIO(b"<html>Internal Server Error</html>"))

    monkeypatch.setattr("agentleak.client.urllib.request.urlopen", boom)
    c = AgentLeakClient(base_url="http://test")
    with pytest.raises(AgentLeakError, match="500"):
        c.list_projects()


def test_request_malformed_json_success_body_raises_clean_error(monkeypatch):
    """A 200 response whose body isn't valid JSON must raise AgentLeakError,
    not leak a raw json.JSONDecodeError to the caller."""
    class _Resp:
        def read(self):
            return b"not valid json {{{"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("agentleak.client.urllib.request.urlopen", lambda req, timeout=None: _Resp())
    c = AgentLeakClient(base_url="http://test")
    with pytest.raises(AgentLeakError, match="non-JSON"):
        c.list_projects()


@pytest.fixture()
def bad_server():
    """Start servers that read one request, send ``reply`` and then close, or
    keep the connection open without closing it when ``hang`` is set."""
    import socket
    import threading

    listeners: list[socket.socket] = []
    release = threading.Event()
    threads: list[threading.Thread] = []

    def start(reply: bytes, *, hang: bool = False) -> str:
        listener = socket.create_server(("127.0.0.1", 0))
        listeners.append(listener)

        def serve() -> None:
            conn, _ = listener.accept()
            with conn:
                conn.recv(65536)
                conn.sendall(reply)
                if hang:
                    release.wait(10)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        threads.append(thread)
        return f"http://127.0.0.1:{listener.getsockname()[1]}"

    yield start
    release.set()
    for thread in threads:
        thread.join(5)
    for listener in listeners:
        listener.close()


CUT_OFF = b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n[{"


@pytest.mark.parametrize(
    ("reply", "hang"),
    [(b"", True), (CUT_OFF, True), (b"", False), (CUT_OFF, False)],
    ids=["no answer", "stalled answer", "closed before answer", "closed during answer"],
)
def test_lost_answer_raises_clean_error(bad_server, reply: bytes, hang: bool):
    base_url = bad_server(reply, hang=hang)
    c = AgentLeakClient(base_url=base_url, timeout=0.3)
    with pytest.raises(AgentLeakError, match="No complete answer") as caught:
        c.list_projects()
    assert base_url in str(caught.value)


def test_cut_off_error_answer_keeps_the_status(bad_server):
    reply = b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 100\r\n\r\n{"
    c = AgentLeakClient(base_url=bad_server(reply), timeout=5)
    with pytest.raises(AgentLeakError, match="503 Service Unavailable"):
        c.list_projects()


def test_watch_keeps_the_local_report_when_the_answer_is_lost(bad_server):
    import agentleak

    with agentleak.watch("p", base_url=bad_server(b""), print_summary=False) as run:
        run.tool_call({"ssn": "123-45-6789"}, target="crm")
    assert run.report is not None and run.report.findings
    assert run.submitted is None
    assert "No complete answer" in (run.submit_error or "")


def test_connect_helper(monkeypatch):
    monkeypatch.setattr(AgentLeakClient, "_request", lambda self, m, p, b=None: [{"id": "proj_0", "name": "x"}])
    from agentleak.client import connect

    c = connect("x", base_url="http://test")
    assert c._project_id == "proj_0"
