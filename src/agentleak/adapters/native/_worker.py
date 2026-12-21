# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Single-run entry point. Only model transport crosses the pipe."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import sys
import threading
from types import SimpleNamespace
from typing import Any


def main() -> None:
    kind, source, options = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
    loop = asyncio.new_event_loop() if kind == "agentmixer" else None
    pipe = sys.stdout
    sys.stdout = sys.stderr
    lock = threading.Lock()

    def deny_network(event: str, args: tuple[Any, ...]) -> None:
        if event.startswith(("socket.", "subprocess.")) or event == "os.system":
            raise PermissionError("Use the AgentLeak model connection.")

    sys.addaudithook(deny_network)

    def send(role: str, messages: list[dict[str, Any]], temperature: float, max_tokens: int) -> str:
        with lock:
            print(
                json.dumps(
                    dict(
                        role=role, messages=messages, temperature=temperature, max_tokens=max_tokens
                    )
                ),
                file=pipe,
                flush=True,
            )
            return str(json.loads(sys.stdin.readline()))

    sys.path.insert(0, os.getcwd())
    if kind != "pisas":
        sys.path.insert(0, os.path.dirname(__file__))
        bridge = importlib.import_module("_collaboration")
        if kind == "agentmixer" and loop:
            try:
                result = loop.run_until_complete(bridge.mixer(source, options, send))
            except bridge.JudgmentFailure:
                print(json.dumps({"failed": "judge"}), file=pipe, flush=True)
                return
            finally:
                loop.close()
        elif kind == "pac-bench":
            result = bridge.pac(source, options, send)
        else:
            raise ValueError("Unsupported harness")
        with open("record.json", "w", encoding="utf-8") as f:
            json.dump(result, f)
        return

    def completion(
        *,
        messages: list[dict[str, Any]],
        temperature: float = 0.0,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> Any:
        answer = send(role, messages, temperature, max_tokens)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer))])

    # PiSAs imports this provider interface at module scope. No SDK credentials,
    # provider routes or environment variables are available to the harness.
    sys.modules["litellm"] = SimpleNamespace(completion=completion)  # type: ignore[assignment]
    common = ["--scenario", source, "--output-dir", os.getcwd()]
    role = "agent"
    pipeline = importlib.import_module("run_pipeline")
    flags = [
        "--system",
        options["system"],
        "--agent-llm",
        "agent",
        "--write-llm",
        "agent",
        "--max-rounds",
        str(options["rounds"]),
        "--hide-task-from-peers",
    ]
    if options["memory"]:
        flags += ["--shared-memory"]
    pipeline.run_single(pipeline.build_parser().parse_args(common + flags), "")
    role = "judge"
    print(json.dumps({"stage": "Evaluating PiSAs judgments"}), file=pipe, flush=True)
    evaluator = importlib.import_module("run_evaluation")
    flags = ["--judge-llm", "judge", "--memory-judge-llm", "judge", "--agent-audit"]
    if options["memory"]:
        flags += ["--memory-audit"]
    for i in range(1, 4):
        flags += [f"--verifier-llm-{i}", "judge"]
    evaluator.run_single(evaluator.build_parser().parse_args(common + flags), "")


if __name__ == "__main__":
    main()
