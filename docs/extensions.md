# Server extensions

`agentleak serve` is complete on its own. An extension is a separate Python
package that an operator installs beside AgentLeak to add what one deployment
needs. AgentLeak does not depend on any extension, and the published wheel
contains none.

## What an extension can do

| Hook | Use |
|---|---|
| `setup(ctx)` | Add routes and middleware. Called after the core API routes and before the page catch-all. `ctx` carries the app, the store, the limits and the `require_user` / `require_admin` dependencies the core routes use |
| `monthly_quota(owner_id, default)` | Decide how many metered actions an account may run per month. `None` leaves the server's quota, `0` is unlimited |
| `monthly_usage(owner_id, since)` | Say how many metered actions count against that quota this month, when several accounts draw on one allowance. `None` counts the account's own |
| `on_run_recorded(run)` | React to a stored run (an alert, a webhook). An exception here is logged and never loses the run |
| `create_store()` | Supply the store, when `create_app` was not given one |
| `meta()` | Add public facts to `GET /api/meta` |
| `project_access(user, project)` | Let an account that does not own a project open it: `"read"` or `"write"`. `None` (the default) refuses |
| `shared_project_owners(user_id)` | List whose projects an account sees beside its own, as `{owner_id: "read" or "write"}`, for the project list and the leaderboard |
| `on_user_created(user, context)` | React to a new account (`context`: `via` is `register` or `agent_onboard`, `accepted_terms`). An exception is logged and never fails the sign-up |

`meta()` can also return `sign_in`, a list of `{"label": ..., "href": ...}`.
The app's sign-in page shows one button per entry, linking to `href`. Only a
same-origin path (one that starts with a single `/`) is shown, so an extension
can add a sign-in method (single sign-on, for example) whose routes it serves
itself, and finish it with `ctx.session_response(user)`.

It can also return `app_links`, in the same shape. The app's sidebar shows
each one to a signed-in account, as a full-page link (the extension serves
that page itself, not the app), under the same same-origin rule.

### Pages inside the app

`app_pages` lists pages the app shows in its own frame: same menu, header,
theme and sign-in as the built-in pages, with no reload between them. Build
each entry with `app_page`, which refuses a path the app already uses and a
file from another server:

```python
from agentleak.web.extensions import Extension, app_page


class Reports(Extension):
    name = "reports"

    def meta(self):
        return {"app_pages": [app_page(
            "Reports", "/reports", "/reports-files/page.js", style="/reports-files/page.css",
            description="Monthly summaries", icon="chart", section="Workspace",
        )]}
```

The page opens at `/app/reports`. `section` puts its entry in the `Workspace`
or `Testing` group of the menu; without it the entry joins the lower menu.
`section="Administration"` (`ADMIN_SECTION`) makes the page a tab of the admin console
(`/app/admin?tab=reports`), shown to admins only and without a header of its
own. Hiding the tab protects nothing: the routes behind it must depend on
`ctx.require_admin`.
`icon` is `badge-check`, `building`, `chart` or `library`. The extension
serves the module and the stylesheet from `setup`. The module exports:

```js
export function mount(root, app) {
  root.textContent = "Hello"
  return () => {}  // optional: called when the reader leaves the page
}
```

`root` is an empty element under the page header. `app` holds:

- `path`: the page's own path.
- `navigate(to)`: go to another page of the app, such as `/projects`. A plain
  link to `/app/...` does the same.
- `setHeader({title, description, actions})`: change the page header.
  `actions` is a list of `{label, href}` buttons.
- `notify(message, "success" | "error")`: show a short message.

Style the page with the app's CSS variables (`hsl(var(--card))`,
`hsl(var(--border))`, `hsl(var(--muted-foreground))`...) and it follows the
light and dark themes by itself. Keep every selector under a class of your
own: the stylesheet stays loaded once the reader moves on. The module runs in
the app's origin with the reader's session, like the rest of the extension.

Three more keys shape sign-up and sign-in:

- `terms`: documents a new account must accept, as `{"label", "href"}`. When
  any extension names one, `/api/auth/register` and `/api/agent/onboard`
  refuse a request without `"accept_terms": true`, and the sign-up page shows
  a required box that links them. A sign-in button offered on the sign-up page
  starts only once the box is ticked, with `accept_terms=1` added to its link.
- `password_reset`: one `{"label", "href"}` link shown under the sign-in form.
- `after_sign_up`: a same-origin path the app opens after a sign-up instead of
  its own overview, such as an onboarding page the extension serves.

### Shared projects

A project has one owner. `project_access` lets an extension open it to other
accounts, at one of two levels:

- **read**: the project, its runs, triage, comparisons, code scans, agent card
  and system map.
- **write**: also run tests and scans, edit the project, its agents and card,
  triage findings and delete runs.

Deleting the project, publishing it, its connect snippet and its API key stay
with the owner: no hook grants them. A collaborator never receives a stored
credential: the project key is not returned to anyone, and an agent's stored
key is kept only while its address (URL, base URL, endpoint, host, path,
method, headers) is unchanged, so a collaborator cannot point an agent at
another server and send the owner's key there. A refused or missing project
answers 404 either way, and a hook that raises grants nothing.

```python
from fastapi import Depends
from agentleak.web.extensions import Extension


class Hello(Extension):
    name = "hello"
    version = "0.1.0"

    def setup(self, ctx):
        @ctx.app.get("/api/hello")
        def hello(user: dict = Depends(ctx.require_user)) -> dict:
            return {"hello": user["email"]}

    def on_run_recorded(self, run):
        if run["blocked"]:
            notify(run["project_id"], run["risk_index"])
```

## How one is loaded

Declare it in the extension package:

```toml
[project.entry-points."agentleak.extensions"]
hello = "hello_pkg.plugin:Hello"
```

or pass it in code: `create_app(extensions=[Hello()])`.

- `AGENTLEAK_EXTENSIONS=0` turns discovery off.
- Local mode (`agentleak serve --local`) never loads a discovered extension:
  that server is one person's own workspace.
- Every loaded extension is named in `GET /api/meta` under `extensions`, so a
  deployment cannot run one unseen. A plain install answers `[]`.
- An extension that fails to import is logged and skipped; the server starts.

## Trust

An extension runs in the server process with the operator's rights, like any
other dependency. The engine, the detectors and the score are not hooks: an
extension cannot change what a trace scores.
