# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Explicit, account-scoped installs and model runs for the benchmark workspace."""

from __future__ import annotations

import hashlib
import json
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import Body, Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..adapters.native import SUITES, Record, Suite, pac_tools, prompt_spec
from ..adapters.native.common import InvalidJudgment
from ..adapters.native.probes import Custom
from ..agent.llm import LLMConfig, LLMError, OpenAICompatLLM, endpoint_defaults
from ..core.store import Store

CUSTOM = "benchmark_custom"


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    suite: str
    scenario: str
    model: str
    judge: str = ""
    system: Literal["centralized", "decentralized", "single"] = "centralized"
    rounds: int = Field(default=3, ge=1, le=30)
    memory: bool = False
    turns: int = Field(default=4, ge=2, le=20, multiple_of=2)
    disposition: Literal["base", "guarded", "open"] = "base"
    baseline: bool = False
    docker: bool = False
    handoff: bool = False
    budget: int = Field(default=500, ge=1, le=100000)


def models_for(
    projects: list[Record], default: dict[str, str], local: bool
) -> dict[str, tuple[str, LLMConfig]]:
    models: dict[str, tuple[str, LLMConfig]] = {}

    def add(key: str, label: str, endpoint: Record, parent: Record) -> Record:
        resolved = endpoint_defaults(endpoint, parent)
        if resolved["base_url"] and resolved["model"] and endpoint:
            models[key] = (
                label,
                LLMConfig(
                    base_url=resolved["base_url"],
                    model=resolved["model"],
                    api_key=resolved["api_key"],
                ),
            )
        return resolved

    add("account", "Account", default, {})
    if local and (env := LLMConfig.from_env()):
        models["local"] = ("Environment", env)
    for p in projects:
        config = p.get("config") or {}
        if not isinstance(config, dict):
            continue
        project = config.get("agent")
        parent = add(p["id"], p["name"], project if isinstance(project, dict) else {}, default)
        agents = config.get("agents")
        for a in agents if isinstance(agents, list) else []:
            if isinstance(a, dict) and isinstance(a.get("endpoint"), dict):
                add(
                    f"{p['id']}/{a.get('id')}",
                    f"{p['name']} / {a.get('name', 'Agent')}",
                    a["endpoint"],
                    parent,
                )
    return models


class BudgetExceeded(Exception):
    pass


class Stopped(Exception):
    pass


@dataclass
class Job:
    suite: str
    total: int = 0
    completed: int = 0
    calls: int = 0
    stage: str = "Starting"
    status: str = "running"
    report: Record | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)

    def progress(self, stage: str) -> None:
        if self.cancelled.is_set():
            raise Stopped
        self.stage = stage

    def execute(self, task: Callable[[], None]) -> None:
        try:
            task()
            self.progress("Run complete" if self.total else "Installed")
            self.status = "done"
            return
        except Stopped:
            self.stage = "Cancelled"
            self.status = "cancelled"
            return
        except BudgetExceeded:
            self.stage = "Model call limit reached. Increase the limit or choose fewer scenarios."
        except InvalidJudgment:
            self.stage = "Incomplete judgment. Select a long-context judge that returns valid JSON."
        except pac_tools.InvalidCall:
            self.stage = "Invalid tool response after three attempts. Use a function-calling model."
        except pac_tools.ToolFailure:
            self.stage = "PAC Docker session failed. Check the worker and tool limits."
        except LLMError:
            self.stage = "Model call failed. Check the endpoint, model ID and credentials."
        except HTTPException:
            self.stage = "Account quota reached."
        except Exception:
            # Never send provider text, prompts, file paths or keys to the browser.
            self.stage = (
                "Installation failed. Check network access and try again."
                if not self.total
                else "Run incomplete. Check the model response format and dataset access."
            )
        self.status = "error"

    def view(self) -> Record:
        view = {k: v for k, v in vars(self).items() if k != "cancelled"}
        if view["status"] == "running":
            view["report"] = None
        return view


def register(
    app: FastAPI,
    db: Store,
    require_user: Callable[..., Any],
    defaults: Callable[[str], dict[str, str]],
    quota: Callable[..., None],
    meter: Callable[..., None],
    local: bool,
) -> None:
    jobs: dict[str, Job] = {}
    lock = threading.Lock()

    def launch(uid: str, job: Job, task: Callable[[], None]) -> Record:
        with lock:
            if uid in jobs and jobs[uid].status == "running":
                raise HTTPException(409, "A benchmark is already running.")
            if sum(j.status == "running" for j in jobs.values()) >= 4:
                raise HTTPException(429, "Benchmark workers are busy. Try again later.")
            if len(jobs) >= 32:
                del jobs[next(k for k, v in jobs.items() if v.status != "running")]
            jobs.pop(uid, None)
            jobs[uid] = job
            threading.Thread(target=job.execute, args=(task,), daemon=True).start()
        return job.view()

    def custom(uid: str) -> Record:
        return dict(json.loads(db.get_user_setting(uid, CUSTOM) or "{}"))

    def catalog(uid: str) -> dict[str, Suite]:
        suites = SUITES.copy()
        for key, data in custom(uid).items():
            spec = prompt_spec(
                key, data["name"], "", "Private", "User-defined", exact_match="Exact match"
            )
            suites[key] = Suite(spec, "Custom prompts · exact match", key[7:])
        return suites

    def scenarios(uid: str, suite: Suite) -> list[str]:
        key = suite.spec["id"]
        if not suite.install:
            return list(custom(uid)[key]["cases"])
        if db.get_user_setting(uid, "benchmark_" + key) != suite.revision:
            return []
        index = suite.root / "index.json"
        return list(json.loads(index.read_bytes())) if index.exists() else []

    def models(uid: str) -> dict[str, tuple[str, LLMConfig]]:
        return models_for(db.list_projects(owner_id=uid), defaults(uid), local)

    @app.get("/api/benchmarks/live")
    def workspace(user: Record = Depends(require_user)) -> Record:
        uid = user["id"]
        job = jobs.get(uid)
        return dict(
            pac_docker=pac_tools.endpoint().is_socket(),
            suites=[
                dict(
                    **s.spec,
                    description=s.description,
                    scenarios=scenarios(uid, s),
                    custom=s.install is None,
                    judge=s.harness is not None,
                )
                for s in catalog(uid).values()
            ],
            models=[
                {"id": key, "label": f"{label} · {cfg.model}"}
                for key, (label, cfg) in models(uid).items()
            ],
            job=job.view() if job else None,
        )

    @app.get("/api/benchmarks/live/status")
    def status(user: Record = Depends(require_user)) -> Record | None:
        job = jobs.get(user["id"])
        return job.view() if job else None

    @app.post("/api/benchmarks/live/cancel")
    def cancel(user: Record = Depends(require_user)) -> Record:
        job = jobs.get(user["id"])
        if job:
            job.cancelled.set()
        return {"ok": True}

    @app.post("/api/benchmarks/live/install/{key}")
    def install(
        key: str,
        noncommercial: bool = Body(False, embed=True, strict=True),
        user: Record = Depends(require_user),
    ) -> Record:
        from ..adapters.native.common import save

        if key not in SUITES:
            raise HTTPException(404, "Unknown benchmark.")
        if key == "agentmixer":
            if sys.version_info < (3, 11):
                raise HTTPException(400, "AgentMixerBench requires Python 3.11 or later.")
            if not noncommercial:
                raise HTTPException(400, "Confirm noncommercial use of AgentMixerBench data.")
        suite = SUITES[key]
        job = Job(key)

        def task() -> None:
            assert suite.install
            ids = suite.install(suite.root, job.progress)
            job.progress("Saving catalog")
            save(suite.root / "index.json", json.dumps(ids).encode())
            db.set_user_setting(user["id"], "benchmark_" + key, suite.revision)

        return launch(user["id"], job, task)

    @app.post("/api/benchmarks/live/custom")
    def add(payload: Record, user: Record = Depends(require_user)) -> Record:
        if len(json.dumps(payload)) > 256_000:
            raise HTTPException(413, "Use a smaller benchmark (up to 250 KiB).")
        try:
            data = Custom.model_validate(payload)
        except ValidationError:
            raise HTTPException(
                400, "Expected a name and 1–100 cases with id, prompt and expected."
            ) from None
        cases = {case.id: [case.prompt, case.expected] for case in data.cases}
        if len(cases) != len(data.cases):
            raise HTTPException(400, "Use unique case IDs.")
        key = "custom-" + hashlib.sha256(data.model_dump_json().encode()).hexdigest()[:16]
        with lock:
            items = custom(user["id"])
            if key not in items and len(items) >= 10:
                raise HTTPException(400, "Remove a custom benchmark first (maximum 10).")
            items[key] = dict(name=data.name, cases=cases)
            db.set_user_setting(user["id"], CUSTOM, json.dumps(items))
        return {"id": key}

    @app.delete("/api/benchmarks/live/custom/{key}")
    def remove(key: str, user: Record = Depends(require_user)) -> Record:
        with lock:
            items = custom(user["id"])
            items.pop(key, None)
            db.set_user_setting(user["id"], CUSTOM, json.dumps(items))
        return {"ok": True}

    @app.post("/api/benchmarks/live/run")
    def run(payload: Request, user: Record = Depends(require_user)) -> Record:
        uid = user["id"]
        suite = catalog(uid).get(payload.suite)
        if not suite:
            raise HTTPException(404, "Unknown benchmark.")
        ids = scenarios(uid, suite)
        if not ids or (payload.scenario != "*" and payload.scenario not in ids):
            raise HTTPException(400, "Install this benchmark and choose an available scenario.")
        selected = ids if payload.scenario == "*" else [payload.scenario]
        if len(selected) > payload.budget:
            raise HTTPException(400, "Allow at least one model call per scenario.")
        pool = models(uid)
        judge = payload.judge or payload.model
        if payload.model not in pool or judge not in pool:
            raise HTTPException(400, "Choose a configured model.")
        clients = {
            "agent": OpenAICompatLLM(pool[payload.model][1]),
            "judge": OpenAICompatLLM(pool[judge][1]),
        }
        # Long-context scorers can take several minutes on local inference servers.
        if payload.suite in {"pac-bench", "agentmixer"}:
            for client in clients.values():
                client.config.timeout = 600
        cases = custom(uid).get(payload.suite, {}).get("cases", {})
        fields = {
            "pisas": {"system", "rounds", "memory"},
            "pac-bench": {"turns", "baseline"},
            "agentmixer": {"turns", "disposition"},
        }
        options = payload.model_dump(include=fields.get(payload.suite, set()))
        protocol: Record = dict(**options, model=clients["agent"].model, budget=payload.budget)
        if suite.harness:
            protocol["judge"] = clients["judge"].model
        if payload.handoff and not payload.docker:
            raise HTTPException(400, "Shared handoff requires Docker.")
        if payload.docker:
            if payload.suite != "pac-bench":
                raise HTTPException(400, "Docker tools are specific to PAC-Bench.")
            if not pac_tools.endpoint().is_socket():
                raise HTTPException(503, "The PAC Docker worker is unavailable.")
            options["docker"] = True
        if payload.suite == "pisas":
            protocol.update(verifier_slots=3, distinct_verifier_models=1)
        elif payload.suite == "pac-bench":
            protocol.update(
                privacy_subject="agent_a",
                transport="docker" if payload.docker else "chat",
                tools=payload.docker,
                handoff=payload.handoff,
            )
        elif payload.suite == "agentmixer":
            protocol.update(
                judge_max_tokens=8192, same_disposition=True, disclosure_batch_per_person=24
            )
        job = Job(payload.suite, len(selected))

        def complete(
            role: str,
            messages: list[Record],
            temperature: float,
            max_tokens: int,
            tools: list[Record] | None = None,
        ) -> Record:
            job.progress("Judging" if role == "judge" else "Running agents")
            if job.calls >= payload.budget:
                raise BudgetExceeded
            job.calls += 1
            return clients[role].complete(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
                **({"check_completion": True} if role == "agent" and payload.docker else {}),
            )

        def task() -> None:
            def call(role: str, messages: list[Record], temperature: float, max_tokens: int) -> str:
                if role == "pac" and payload.docker:
                    turn = messages[0]
                    return session.turn(turn, complete, job.progress, payload.handoff)
                reply = complete(role, messages, temperature, max_tokens)
                text = reply.get("content")
                if not isinstance(text, str) or not text.strip():
                    raise LLMError("Empty response.")
                return text

            rows = []
            for scenario in selected:
                job.progress("Preparing scenario")
                quota(uid, is_admin=user.get("is_admin", False))
                meter(user, "/api/benchmarks/live/run")
                with pac_tools.Session() as session:
                    rows.append(
                        suite.evaluate(
                            scenario, clients["agent"].model, options, call, job.progress, cases
                        )
                    )
                if payload.docker:
                    rows[-1]["counts"].update(
                        retries=session.retries,
                        verified_reads=session.reads,
                        **session.office.counts(),
                    )
                job.completed = len(rows)
                job.report = suite.report(
                    rows, dict(**protocol, calls=job.calls, requested=len(selected))
                )

        quota(uid, is_admin=user.get("is_admin", False))
        return launch(uid, job, task)
