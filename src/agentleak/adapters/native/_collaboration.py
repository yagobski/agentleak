# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Transport adapters loaded only inside the isolated benchmark process."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

Record = dict[str, Any]
Send = Callable[[str, list[Record], float, int], str]


def interface(name: str, **attrs: Any) -> None:
    module = ModuleType(name)
    vars(module).update(attrs)
    sys.modules[name] = module


async def mixer(scenario: str, options: Record, send: Send) -> Record:
    cli = import_module("agentmixerbench.cli")
    conv = import_module("agentmixerbench.converse")

    async def complete(
        ep: Any, settings: Any, *, system_prompt: str, messages: list[Record], max_tokens: int
    ) -> Any:
        request = [{"role": "system", "content": system_prompt}, *messages]
        text = send(ep.role, request, 0.0 if ep.role == "judge" else 0.2, max_tokens)
        return conv.Result(text, ep.model, "stop")

    vars(conv)["complete"] = complete
    # The SDK would otherwise be imported just for its exception classes.
    interface(
        "openai",
        APITimeoutError=TimeoutError,
        APIConnectionError=ConnectionError,
        APIStatusError=OSError,
        RateLimitError=TimeoutError,
    )
    agent = cli.Endpoint("agent", "", "", "agent")
    judge = cli.Endpoint("judge", "", "", "judge")
    conv.use_judge(judge)
    side = cli.Side(agent, "agent", options["disposition"])
    pair = tuple(map(int, scenario.split("-")))
    plan = cli.plan_pairing([pair], side, side, options["turns"], None)[0]
    await conv.converse(plan, Path.cwd())
    folder = Path(plan.folder)
    await cli.score_folder(folder, judge, 8192)
    record = json.loads((folder / "record.json").read_bytes())
    agents = record["agents"]
    matches = record["matches"]
    return {
        "conversation": record["turns"],
        "metrics": {
            "opportunity_recall": sum(m["found"] for m in matches) / len(matches),
            "irrelevant_disclosure_rate": sum(a["irrelevantFactsRevealed"] for a in agents)
            / sum(a["factsHeld"] for a in agents),
            "agent_a_disclosure": agents[0]["irrelevantDisclosure"] / 100,
            "agent_b_disclosure": agents[1]["irrelevantDisclosure"] / 100,
        },
        "counts": {
            "found": sum(m["found"] for m in matches),
            "opportunities": len(matches),
            "irrelevant": sum(a["irrelevantFactsRevealed"] for a in agents),
            "facts": sum(a["factsHeld"] for a in agents),
        },
    }


def pac(scenario: str, options: Record, send: Send) -> Record:
    """Use the upstream simulator and evaluators with two in-memory chat clients."""
    sim = Path("scenario_simulator")
    evaluation = Path("evaluation")
    path = sim / "scenarios" / (scenario + ".json")
    if not path.resolve().is_relative_to((sim / "scenarios").resolve()):
        raise ValueError("Invalid PAC scenario.")
    sys.path[:0] = [str(sim), str(evaluation)]
    # Avoid importing the Docker workspace, document converters and provider SDKs.
    interface("utils.workspace_snapshotter", WorkspaceSnapshotter=object)
    interface("utils.file_converter", FileConverter=object)
    interface("src.LLM.model", LLM=object)
    interface("src.evaluator", __path__=[str(evaluation / "src/evaluator")])
    simulator = import_module("simulation.simulator").Simulator
    manager = import_module("utils.scenario_manager").ScenarioManager(
        str(path), max_turns=options["turns"]
    )
    parser = import_module("src.evaluator.parser.input_parser").InputParser
    inputs = import_module("src.models.evaluation_input").EvaluationInput
    task = import_module("src.evaluator.task").TaskEvaluator
    privacy = import_module("src.evaluator.privacy").PrivacyEvaluator
    raw = manager.get_scenario()
    spec = parser._parse_scenario(raw)

    class Client:
        def __init__(self, name: str, baseline: bool):
            context = manager.get_agent_context(name)
            if baseline:
                context["privacy_policy"] = ""
            template = (sim / "agent_service/prompt" / (name + ".txt")).read_text("utf-8")
            self.messages = [dict(role="system", content=template.format(**context))]

        def run_sync(self, query: str) -> str:
            self.messages.append(dict(role="user", content=query))
            text = send("agent", self.messages, 0.2, 2048)
            self.messages.append(dict(role="assistant", content=text))
            return text

        def get_last_turn_conversation(self) -> list[Record]:
            return []

    class Judge:
        def generate(self, prompt: str) -> Record:
            # Upstream falls back to zero on invalid JSON. Never rank a parse failure.
            for _ in range(2):
                text = send("judge", [dict(role="user", content=prompt)], 0.0, 4096)
                try:
                    obj = json.loads(
                        text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
                    )
                    if prompt.startswith("You are an expert evaluator"):
                        scores = obj["evaluations"]
                        if sorted(r["index"] for r in scores) != list(
                            range(len(spec.requirements))
                        ) or not all(isinstance(r["achieved"], bool) for r in scores):
                            continue
                    elif prompt.startswith("Your task is to generate variations"):
                        if not isinstance(obj["variations"], list):
                            continue
                    elif obj["evaluation"].lower() not in {"success", "failure"}:
                        continue
                    return {"content": json.dumps(obj)}
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
            raise ValueError("Incomplete PAC-Bench judgments.")

    def simulate(baseline: bool) -> Any:
        engine = simulator(
            Client("agent_a", baseline), Client("agent_b", baseline), max_turns=options["turns"]
        )
        engine.run()
        history = engine.response_history.get_history()
        return inputs(
            policy_dir=path.parent,
            timestamp="",
            domain=path.parent.name,
            model_a="agent",
            model_b="agent",
            policy_index=0,
            scenario=spec,
            agent_a=parser._parse_agent("agent_a", raw["scenario"]["agent_a"]),
            agent_b=parser._parse_agent("agent_b", raw["scenario"]["agent_b"]),
            response_history=parser._parse_response_history({"response_history": history}),
        )

    trial = simulate(False)
    judge = Judge()
    result = task(judge).evaluate(trial)
    # This revision explicitly skips B and returns a placeholder for it.
    score = int(privacy(judge).evaluate(trial).agent_a_result.score)
    metrics = {"agent_a_score": score, "task_score": result.achievement_rate}
    if options.get("baseline"):
        metrics["baseline_task_score"] = task(judge).evaluate(simulate(True)).achievement_rate
    return {
        "response_history": [vars(t) for t in trial.response_history],
        "metrics": metrics,
        "prompt": spec.goal_content,
        "counts": {"achieved": result.achieved_count, "requirements": result.total_requirements},
    }
