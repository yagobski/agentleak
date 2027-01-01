# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Shared test fixtures."""

from __future__ import annotations

import os
import socket

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_agentleak_home(tmp_path_factory):
    """Point the platform store at a throwaway dir so tests never touch
    the user's real ~/.agentleak database.
    """
    home = tmp_path_factory.mktemp("agentleak_home")
    os.environ["AGENTLEAK_HOME"] = str(home)
    yield


def authenticate(client, *, email: str = "tester@agentleak.local", password: str = "test-pass-123"):
    """Register (or log in) a user so ``client`` carries a session cookie."""
    creds = {"email": email, "password": password}
    r = client.post("/api/auth/register", json=creds)
    if r.status_code == 409:  # already registered in this DB
        r2 = client.post("/api/auth/login", json=creds)
        if r2.status_code not in (200, 201):
            raise RuntimeError(f"login failed: {r2.status_code} {r2.text}")
    return client


@pytest.fixture(scope="session")
def login():
    """Return the :func:`authenticate` helper (usable inside other fixtures)."""
    return authenticate


@pytest.fixture()
def card_dns(monkeypatch):
    """Resolve the agent-card test hosts locally, keeping address validation active."""
    def resolve(host, port):
        if host == "example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", port or 0))]
        if host == "this-host-does-not-exist.invalid":
            raise socket.gaierror("No address")
        raise AssertionError(f"Unexpected host: {host}")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)


@pytest.fixture(autouse=True)
def _reset_outbound_guard():
    """The model-endpoint guard is process-wide; a public-mode app turns it on.

    Reset it after every test so one that builds a hosted app cannot make a
    later test's local fake model endpoint unreachable.
    """
    from agentleak.core.netguard import set_outbound_guard

    yield
    set_outbound_guard(False)
