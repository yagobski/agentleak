# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Public-SaaS runtime limits and configuration.

AgentLeak runs in two shapes from the same code:

* **Local / self-hosted** (default) — no quotas, no per-IP throttling, and the
  process may use an ``OPENROUTER_API_KEY`` from its environment. This keeps the
  ``python -m agentleak serve`` developer loop frictionless.
* **Public mode** (``AGENTLEAK_PUBLIC_MODE=1``) — the hosted, free-for-agents
  deployment. Turns on a monthly free-tier quota, per-IP anti-abuse throttling,
  secure cookies, and BYOK enforcement (the platform never spends its own money
  on an agent's LLM calls).

Every knob is individually overridable via an environment variable so an
operator can tune a public deployment without a code change.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Limits:
    """Resolved runtime limits for the current process."""

    public_mode: bool
    #: Metered actions allowed per calendar month per account. 0 = unlimited.
    free_monthly_quota: int
    #: New registrations allowed per client IP per hour. 0 = unlimited.
    register_per_ip_hour: int
    #: Requests allowed per client IP per minute (global DoS guard). 0 = off.
    global_ip_per_minute: int
    #: When true, ignore any process-level LLM key so free runs are BYOK-only.
    force_byok: bool
    #: Send the session cookie with the Secure attribute (HTTPS only).
    cookie_secure: bool
    #: Single-user mode for a loopback install: no sign-in, one implicit owner.
    #:
    #: A tool whose first claim is "100% local, nothing leaves your machine"
    #: should not open by asking for an email address. This removes that, and it
    #: is deliberately explicit rather than inferred: an unauthenticated web app
    #: that switches itself on is the wrong failure to be clever about. It
    #: cannot coexist with public mode, and ``run_server`` refuses to bind
    #: anything but loopback while it is on.
    local_mode: bool = False

    @classmethod
    def from_env(cls) -> Limits:
        public = _env_flag("AGENTLEAK_PUBLIC_MODE", False)
        local = _env_flag("AGENTLEAK_LOCAL_MODE", False)
        if local and public:
            raise RuntimeError(
                "AGENTLEAK_LOCAL_MODE and AGENTLEAK_PUBLIC_MODE are mutually "
                "exclusive: local mode serves an unauthenticated single-user "
                "workspace, and public mode is a hosted multi-account service. "
                "Refusing to start rather than guessing which one you meant."
            )
        # Public mode flips the sensible-for-a-hosted-service defaults on; each
        # can still be overridden explicitly.
        return cls(
            public_mode=public,
            free_monthly_quota=_env_int(
                "AGENTLEAK_FREE_MONTHLY_QUOTA", 1000 if public else 0
            ),
            register_per_ip_hour=_env_int(
                "AGENTLEAK_REGISTER_IP_LIMIT", 10 if public else 0
            ),
            global_ip_per_minute=_env_int(
                "AGENTLEAK_IP_RATE_LIMIT", 240 if public else 0
            ),
            force_byok=_env_flag("AGENTLEAK_FORCE_BYOK", public),
            cookie_secure=_env_flag("AGENTLEAK_COOKIE_SECURE", public),
            local_mode=local,
        )


def month_start(now: float | None = None) -> float:
    """Unix timestamp for 00:00 UTC on the first day of the current month."""
    dt = datetime.fromtimestamp(now if now is not None else time.time(), tz=timezone.utc)
    first = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return first.timestamp()


def next_month_start(now: float | None = None) -> float:
    """Unix timestamp for when the monthly quota window resets."""
    dt = datetime.fromtimestamp(now if now is not None else time.time(), tz=timezone.utc)
    if dt.month == 12:
        nxt = dt.replace(year=dt.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        nxt = dt.replace(month=dt.month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return nxt.timestamp()


TRUSTED_PROXY_HOPS_ENV = "AGENTLEAK_TRUSTED_PROXY_HOPS"


def trusted_proxy_hops(*, public_mode: bool | None = None) -> int:
    """How many reverse proxies in front of this process are trusted to have
    written an ``X-Forwarded-For`` entry (``AGENTLEAK_TRUSTED_PROXY_HOPS``).

    Default: 1 in public mode (the hosted deployment sits behind one reverse
    proxy), 0 otherwise (the server is reached directly and the header is not
    read). Behind a CDN and a reverse proxy, set it to 2.
    """
    if public_mode is None:
        public_mode = _env_flag("AGENTLEAK_PUBLIC_MODE", False)
    return max(0, _env_int(TRUSTED_PROXY_HOPS_ENV, 1 if public_mode else 0))


def client_ip(
    headers: dict[str, str], fallback: str, *, trusted_hops: int | None = None
) -> str:
    """The client address a per-address limit may rely on.

    Each proxy appends the address it received the request from to
    ``X-Forwarded-For``. With ``n`` trusted proxies, the entry ``n`` places
    from the right was written by a proxy we operate; every entry to its left
    was supplied by the client and can be forged, so it is never used. With no
    trusted proxy, or a header shorter than ``n`` entries (the request did not
    come through the whole chain), the address is the socket peer.

    ``trusted_hops`` defaults to :func:`trusted_proxy_hops`.
    """
    hops = trusted_proxy_hops() if trusted_hops is None else trusted_hops
    xff = headers.get("x-forwarded-for") or headers.get("X-Forwarded-For")
    if hops > 0 and xff:
        entries = [h.strip() for h in xff.split(",") if h.strip()]
        if len(entries) >= hops:
            return entries[-hops]
    return fallback or "unknown"
