# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Bounded line reading, and the MCP proxy's use of it."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import textwrap

import pytest

from agentleak._bounded_io import (
    DEFAULT_MAX_LINE,
    MAX_LINE_ENV,
    LineTooLong,
    iter_bounded_lines,
    max_line_from_env,
)


def test_lines_under_the_bound_come_out_unchanged():
    text = "one\n\ntwo\nlast without newline"
    assert list(iter_bounded_lines(io.StringIO(text), 64)) == list(io.StringIO(text))


def test_a_line_exactly_at_the_bound_passes():
    line = "x" * 9 + "\n"
    assert list(iter_bounded_lines(io.StringIO(line + "y\n"), 10)) == [line, "y\n"]


def test_a_line_past_the_bound_raises_and_reads_no_further():
    class Counting(io.StringIO):
        asked = 0

        def readline(self, size=-1):  # noqa: ANN001, ANN201
            assert size > 0, "an unbounded readline defeats the bound"
            data = super().readline(size)
            Counting.asked += len(data)
            return data

    stream = Counting("ok\n" + "x" * 10_000)
    lines = iter_bounded_lines(stream, 100)
    assert next(lines) == "ok\n"
    with pytest.raises(LineTooLong) as err:
        next(lines)
    assert err.value.limit == 100
    assert MAX_LINE_ENV in str(err.value)
    assert Counting.asked <= 3 + 100


def test_limit_must_be_positive():
    with pytest.raises(ValueError):
        list(iter_bounded_lines(io.StringIO("a\n"), 0))


@pytest.mark.parametrize(("raw", "expected"), [
    ("", DEFAULT_MAX_LINE), ("abc", DEFAULT_MAX_LINE), ("0", DEFAULT_MAX_LINE),
    ("-5", DEFAULT_MAX_LINE), ("4096", 4096),
])
def test_bound_from_environment(monkeypatch, raw, expected):
    monkeypatch.setenv(MAX_LINE_ENV, raw)
    assert max_line_from_env() == expected


_SERVER = textwrap.dedent("""
    import sys
    for line in sys.stdin:
        if '"flood"' in line:
            sys.stdout.write("x" * 50000)   # no newline
            sys.stdout.flush()
        else:
            sys.stdout.write(line)
            sys.stdout.flush()
""")


def _proxy(tmp_path, requests: str, limit: str) -> subprocess.CompletedProcess:
    server = tmp_path / "server.py"
    server.write_text(_SERVER, encoding="utf-8")
    env = {**os.environ, MAX_LINE_ENV: limit}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "agentleak", "proxy", "--quiet", "--", sys.executable, str(server)],
        input=requests, capture_output=True, text=True, timeout=60, env=env,
    )


def test_proxy_stops_when_the_server_sends_an_unterminated_oversize_line(tmp_path):
    done = _proxy(tmp_path, '{"jsonrpc":"2.0","id":1,"method":"flood"}\n', "4096")
    assert done.returncode != 0
    assert "session stopped" in done.stderr
    assert "x" * 5000 not in done.stdout


def test_proxy_stops_when_the_client_sends_an_oversize_line(tmp_path):
    done = _proxy(tmp_path, '{"jsonrpc":"2.0","id":1,"method":"ping","pad":"' + "y" * 9000 + '"}\n', "4096")
    assert done.returncode != 0
    assert "client sent" in done.stderr


def test_proxy_still_relays_ordinary_lines(tmp_path):
    done = _proxy(tmp_path, '{"jsonrpc":"2.0","id":7,"method":"ping"}\n', "4096")
    assert done.returncode == 0, done.stderr
    assert '"id": 7' in done.stdout or '"id":7' in done.stdout


def test_proxy_exits_promptly_after_oversize_server_line_with_open_stdin(tmp_path):
    server = tmp_path / "server.py"
    server.write_text(_SERVER, encoding="utf-8")
    env = {**os.environ, MAX_LINE_ENV: "4096"}
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "agentleak", "proxy", "--quiet", "--", sys.executable, str(server)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert proc.stdin and proc.stdout and proc.stderr
    try:
        proc.stdin.write('{"jsonrpc":"2.0","id":1,"method":"flood"}\n')
        proc.stdin.flush()
        # Keep proc.stdin open: the proxy must exit on its own once the server
        # sends an oversize line.
        returncode = proc.wait(timeout=5)
        stderr = proc.stderr.read()
        stdout = proc.stdout.read()
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
        pytest.fail("proxy hung waiting on open client stdin after oversize server line")
    finally:
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass
    assert returncode != 0
    assert "session stopped" in stderr
    assert "x" * 5000 not in stdout
