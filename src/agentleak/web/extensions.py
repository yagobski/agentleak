# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Server extensions: how another package adds to ``agentleak serve``.

The engine, the CLI and this server are complete on their own. An extension is
a separate Python package that an operator installs beside AgentLeak to add
what a particular deployment needs: other routes, another monthly quota for an
account (or one allowance several accounts share), a reaction to a stored run, another store. Nothing here knows what an
extension is for, and nothing in AgentLeak depends on one being installed.

An extension is found in one of two ways:

* it is passed to :func:`agentleak.web.app.create_app` (``extensions=[...]``);
* its package declares an entry point in the ``agentleak.extensions`` group::

      [project.entry-points."agentleak.extensions"]
      my_extension = "my_package.plugin:MyExtension"

  The entry point names an :class:`Extension` subclass (or a callable that
  returns an instance). Discovery is skipped when ``AGENTLEAK_EXTENSIONS=0``
  and in local mode, where the server is one person's own workspace.

Every loaded extension is named in ``GET /api/meta`` under ``extensions``, so a
deployment cannot run one unseen.

An extension runs in the server process with the operator's rights, exactly as
any other installed dependency does. Install only code you would import.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from importlib import metadata
from typing import Any

from ..core.store import Store

ENTRY_POINT_GROUP = "agentleak.extensions"
log = logging.getLogger("agentleak.extensions")


@dataclass
class ExtensionContext:
    """What an extension is handed once the core routes exist.

    ``require_user`` and ``require_admin`` are the FastAPI dependencies the
    core routes use, so an extension route authenticates the same way.
    """

    app: Any
    store: Store
    limits: Any
    require_user: Callable[..., dict[str, Any]]
    require_admin: Callable[..., dict[str, Any]]
    public_base_url: Callable[[Any], str]
    #: Create a signed-in session for a user and return a response carrying
    #: the session cookie (for an extension that signs people in another way).
    session_response: Callable[[dict[str, Any]], Any]
    extras: dict[str, Any] = field(default_factory=dict)


class Extension:
    """Base class. Override only what the extension needs."""

    #: Shown in ``/api/meta``. Keep it short and stable.
    name: str = "extension"
    version: str = ""

    def create_store(self) -> Store | None:
        """Return the store the server should use, or ``None`` for the default.

        Called before the application is built, and only when the caller of
        ``create_app`` did not pass a store. The first extension that returns
        one wins.
        """
        return None

    def setup(self, ctx: ExtensionContext) -> None:
        """Add routes, middleware and listeners. Called once per application,
        after the core API routes and before the page catch-all."""

    def monthly_quota(self, owner_id: str, default: int) -> int | None:
        """The metered actions this account may run per month.

        ``default`` is the server's own quota (0 means unlimited). Return
        ``None`` to leave it alone, 0 for unlimited, or another number.
        """
        return None

    def monthly_usage(self, owner_id: str, since: float) -> int | None:
        """The metered actions that count against this account's quota.

        ``since`` is the start of the current month (epoch seconds). Return
        ``None`` to count the account's own actions, or a number when several
        accounts draw on one allowance.
        """
        return None

    def on_run_recorded(self, run: dict[str, Any]) -> None:
        """A run was stored. ``run`` is the stored row with its report.

        Called in the request that stored it. An exception raised here is
        logged and never fails that request.
        """

    def project_access(self, user: dict[str, Any], project: dict[str, Any]) -> str | None:
        """Access an account has to a project it does not own.

        ``"write"`` lets it run, scan and edit the project; ``"read"`` lets it
        look. ``None`` (the default) leaves the project to its owner. Deleting
        a project, publishing it and its API key always stay with the owner.
        """
        return None

    def shared_project_owners(self, user_id: str) -> dict[str, str]:
        """Accounts whose projects this account sees, with the access level.

        Used to list shared projects next to the account's own. Return the
        same levels :meth:`project_access` grants.
        """
        return {}

    def on_user_created(self, user: dict[str, Any], context: dict[str, Any]) -> None:
        """An account was created through ``/api/auth/register`` or
        ``/api/agent/onboard``.

        ``context`` says how: ``{"via": "register" | "agent_onboard",
        "accepted_terms": bool}``. An exception here is logged and never fails
        the sign-up.
        """

    def meta(self) -> dict[str, Any]:
        """Extra public facts for ``/api/meta`` (no secrets).

        Keys the app reads, each a list of ``{"label", "href"}`` with a
        same-origin ``href``: ``sign_in`` (buttons on the sign-in page),
        ``app_links`` (sidebar links) and ``terms`` (documents a new account
        must accept). ``app_pages`` lists pages shown inside the app, each
        built with :func:`app_page`. ``after_sign_up`` is a same-origin path the app opens
        after a sign-up.
        """
        return {}


def same_origin_path(value: Any) -> bool:
    """A path on this server: ``/x``, never ``//host`` or a backslash."""
    return isinstance(value, str) and value.startswith("/") and not value.startswith("//") and "\\" not in value


#: Paths the app keeps for its own pages; an extension page cannot take one.
APP_PATHS = frozenset({
    "admin", "analyze", "benchmarks", "compare", "login", "playground", "projects",
    "register", "runs", "scenarios", "settings", "welcome",
})


#: The ``section`` that makes a page a tab of the admin console. An engine
#: without this name would show such a page in everyone's menu.
ADMIN_SECTION = "Administration"


def app_page(
    label: str,
    path: str,
    module: str,
    *,
    style: str = "",
    description: str = "",
    icon: str = "",
    section: str = "",
) -> dict[str, str]:
    """One entry of ``app_pages``: a page the app shows inside its own frame.

    ``path`` is one segment under the app (``/reports`` opens at
    ``/app/reports``). ``module`` is a same-origin JavaScript module that
    exports ``mount(root, app)``, and ``style`` an optional stylesheet. The
    menu entry sits in the group named ``section`` (``Workspace`` or
    ``Testing``), or in the lower menu. ``section=ADMIN_SECTION`` makes it a
    tab of the admin console instead, shown to admins only; its routes still
    have to depend on ``require_admin``. See docs/extensions.md.
    """
    name = path[1:]
    if not (path.startswith("/") and name and name.isascii() and name.replace("-", "").isalnum() and name == name.lower()):
        raise ValueError(f"app page path {path!r} must be one lowercase segment, such as /reports")
    if name in APP_PATHS:
        raise ValueError(f"app page path {path!r} is one of the app's own pages")
    if not label.strip():
        raise ValueError("an app page needs a label")
    if not same_origin_path(module) or (style and not same_origin_path(style)):
        raise ValueError("an app page's module and style must be paths on this server")
    return {
        "label": label, "path": path, "module": module, "style": style,
        "description": description, "icon": icon, "section": section,
    }


def _discovery_enabled() -> bool:
    return os.environ.get("AGENTLEAK_EXTENSIONS", "1").strip().lower() not in {
        "0", "false", "no", "off",
    }


def discover() -> list[Extension]:
    """Instantiate every extension declared by an installed package."""
    if not _discovery_enabled():
        return []
    found: list[Extension] = []
    for ep in sorted(metadata.entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            obj = ep.load()
            ext = obj() if callable(obj) else obj
        except Exception:  # noqa: BLE001 - a broken add-on must not stop the server
            log.exception("AgentLeak extension %r failed to load; continuing without it", ep.name)
            continue
        if not isinstance(ext, Extension):
            log.error("AgentLeak extension %r is not an Extension; ignored", ep.name)
            continue
        found.append(ext)
    return found


class Extensions:
    """The extensions of one application, called in a fixed order."""

    def __init__(self, extensions: Iterable[Extension] = ()) -> None:
        self._items: list[Extension] = list(extensions)

    def __iter__(self):  # noqa: ANN204
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def create_store(self) -> Store | None:
        for ext in self._items:
            store = ext.create_store()
            if store is not None:
                return store
        return None

    def setup(self, ctx: ExtensionContext) -> None:
        for ext in self._items:
            ext.setup(ctx)
        if self._items:
            ctx.store.add_run_listener(self.on_run_recorded)

    def monthly_quota(self, owner_id: str, default: int) -> int:
        """The first extension with an opinion decides; otherwise ``default``."""
        for ext in self._items:
            try:
                quota = ext.monthly_quota(owner_id, default)
            except Exception:  # noqa: BLE001 - never turn a quota lookup into a 500
                log.exception("extension %r failed in monthly_quota", ext.name)
                continue
            if quota is not None:
                return max(int(quota), 0)
        return default

    def monthly_usage(self, owner_id: str, since: float) -> int | None:
        """The first extension with an opinion decides; ``None`` otherwise."""
        for ext in self._items:
            try:
                used = ext.monthly_usage(owner_id, since)
            except Exception:  # noqa: BLE001 - never turn a quota lookup into a 500
                log.exception("extension %r failed in monthly_usage", ext.name)
                continue
            if used is not None:
                return max(int(used), 0)
        return None

    def project_access(self, user: dict[str, Any], project: dict[str, Any]) -> str | None:
        """The first extension with an opinion decides; a failure grants nothing."""
        for ext in self._items:
            try:
                level = ext.project_access(user, project)
            except Exception:  # noqa: BLE001 - an error must never open a project
                log.exception("extension %r failed in project_access", ext.name)
                return None
            if level is not None:
                return level if level in ("read", "write") else None
        return None

    def shared_project_owners(self, user_id: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for ext in self._items:
            try:
                owners = ext.shared_project_owners(user_id) or {}
            except Exception:  # noqa: BLE001
                log.exception("extension %r failed in shared_project_owners", ext.name)
                continue
            for owner_id, level in owners.items():
                if level in ("read", "write") and owner_id != user_id:
                    out.setdefault(str(owner_id), level)
        return out

    def on_run_recorded(self, run: dict[str, Any]) -> None:
        for ext in self._items:
            try:
                ext.on_run_recorded(run)
            except Exception:  # noqa: BLE001 - a listener never loses a run
                log.exception("extension %r failed in on_run_recorded", ext.name)

    def on_user_created(self, user: dict[str, Any], context: dict[str, Any]) -> None:
        for ext in self._items:
            try:
                ext.on_user_created(user, dict(context))
            except Exception:  # noqa: BLE001 - a listener never fails a sign-up
                log.exception("extension %r failed in on_user_created", ext.name)

    def terms(self) -> list[dict[str, str]]:
        """Documents a new account must accept, from every extension."""
        out: list[dict[str, str]] = []
        for entry in self.meta():
            for link in entry.get("terms") or []:
                if isinstance(link, dict) and same_origin_path(link.get("href")) and str(link.get("label") or "").strip():
                    out.append({"label": str(link["label"]), "href": str(link["href"])})
        return out

    def meta(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for ext in self._items:
            entry: dict[str, Any] = {"name": ext.name}
            if ext.version:
                entry["version"] = ext.version
            try:
                entry.update(ext.meta())
            except Exception:  # noqa: BLE001
                log.exception("extension %r failed in meta", ext.name)
            out.append(entry)
        return out


__all__ = [
    "ADMIN_SECTION",
    "ENTRY_POINT_GROUP",
    "Extension",
    "ExtensionContext",
    "Extensions",
    "app_page",
    "discover",
    "same_origin_path",
]
