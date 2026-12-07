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

`meta()` can also return `sign_in`, a list of `{"label": ..., "href": ...}`.
The app's sign-in page shows one button per entry, linking to `href`. Only a
same-origin path (one that starts with a single `/`) is shown, so an extension
can add a sign-in method (single sign-on, for example) whose routes it serves
itself, and finish it with `ctx.session_response(user)`.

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
