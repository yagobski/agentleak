# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Small, bounded resource cache. All URLs come from the installed application."""

from __future__ import annotations

import os
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

Progress = Callable[[str], None]
Call = Callable[[str, list[dict[str, Any]], float, int], str]


class InvalidJudgment(Exception):
    pass


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=35) as response:
        data = response.read(24 * 1024 * 1024 + 1)
    if not data or len(data) > 24 * 1024 * 1024:
        raise ValueError("Invalid benchmark resource size.")
    return data


def save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def execute(
    kind: str, tmp: str, source: str, options: dict[str, Any], call: Call, progress: Progress
) -> None:
    """Route the model transport of a pinned harness to the parent process."""
    import json
    import subprocess
    import sys
    import threading

    worker = Path(__file__).with_name("_worker.py").resolve()
    command = [
        sys.executable,
        "-I",
        "-S",
        "-B",
        str(worker),
        kind,
        source,
        json.dumps(options),
    ]
    progress("Running " + kind)
    with subprocess.Popen(
        command,
        cwd=tmp,
        env={},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    ) as proc:
        assert proc.stdout is not None and proc.stdin is not None
        timeout = threading.Timer(3600, proc.kill)
        timeout.start()
        try:
            for line in proc.stdout:
                packet = json.loads(line)
                if packet.get("failed") == "judge":
                    raise InvalidJudgment
                if "stage" in packet:
                    progress(packet["stage"])
                    continue
                reply = call(
                    packet["role"],
                    packet["messages"],
                    packet["temperature"],
                    packet["max_tokens"],
                )
                proc.stdin.write(json.dumps(reply) + "\n")
                proc.stdin.flush()
            if proc.wait() != 0:
                raise ValueError("Benchmark did not finish. Check model output and retry.")
        finally:
            timeout.cancel()
            if proc.poll() is None:
                proc.kill()
