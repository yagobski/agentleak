# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Worker-only resource samples, without command lines or model paths."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any


class EngineMetrics:
    def __init__(self) -> None:
        self._samples: dict[int, tuple[str, float, float, float | None]] = {}
        self._lock = threading.Lock()

    def _read(self, pid: int) -> tuple[float | None, int | None]:
        try:
            if sys.platform.startswith("linux"):
                # The parenthesized process name may contain spaces or ')'s.
                fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
                start = fields[19]
                cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
                rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
                now = time.monotonic()
                previous = self._samples.get(pid)
                percent = None
                if previous and previous[0] == start:
                    elapsed = now - previous[1]
                    if elapsed < 0.5:
                        return previous[3], rss
                    percent = round(max(0.0, cpu - previous[2]) * 100 / elapsed, 1)
                self._samples[pid] = (start, now, cpu, percent)
                return percent, rss
            if os.name == "posix":
                usage, size = subprocess.check_output(
                    ["/bin/ps", "-p", str(pid), "-o", "%cpu=,rss="],
                    env={"LC_ALL": "C"},
                    timeout=1,
                    stderr=subprocess.DEVNULL,
                ).split()
                return float(usage), int(size) * 1024
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
        return None, None

    def snapshot(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            live = set()
            for row in data["engines"]:
                pid = row.pop("pid")
                if pid is not None:
                    live.add(pid)
                row["cpu_percent"], row["rss_bytes"] = self._read(pid) if pid else (None, None)
            for old in self._samples.keys() - live:
                del self._samples[old]
        return data
