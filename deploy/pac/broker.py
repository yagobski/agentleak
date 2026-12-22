# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""One systemd socket-activated session. No caller-supplied Docker arguments."""

import json
import secrets
import signal
import subprocess
import sys
from contextlib import ExitStack

IMAGE = "agentleak-pac:0.30.2"
LIMIT = 4 * 1024 * 1024


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, check=check, timeout=40)


def line(stream):
    data = stream.readline(LIMIT + 1)
    if len(data) > LIMIT or not data.endswith(b"\n"):
        raise EOFError
    return data


def stop(*_):
    raise TimeoutError


def main():
    signal.signal(signal.SIGALRM, stop)
    signal.signal(signal.SIGTERM, stop)
    volume = "pac-" + secrets.token_hex(16)
    agents = {}
    with ExitStack() as cleanup:
        docker(
            "volume",
            "create",
            "--driver",
            "local",
            "--opt",
            "type=tmpfs",
            "--opt",
            "device=tmpfs",
            "--opt",
            "o=size=16m,nr_inodes=512,uid=10001,gid=10001,noexec,nosuid,nodev",
            volume,
        )
        cleanup.callback(docker, "volume", "rm", volume, check=False)
        while True:
            signal.alarm(700)
            data = sys.stdin.buffer.readline(LIMIT + 1)
            if not data:
                return
            if len(data) > LIMIT:
                raise ValueError
            packet = json.loads(data)
            key = packet["agent"]
            if key not in ("agent_a", "agent_b"):
                raise ValueError
            if key not in agents:
                name = volume + "-" + key
                agents[key] = cleanup.enter_context(
                    subprocess.Popen(
                        [
                            "docker",
                            "run",
                            "--pull=never",
                            "--rm",
                            "-i",
                            "--init",
                            "--name",
                            name,
                            "--network=none",
                            "--read-only",
                            "--cap-drop=ALL",
                            "--security-opt=no-new-privileges",
                            "--user=10001:10001",
                            "--pids-limit=96",
                            "--memory=768m",
                            "--cpus=1",
                            "--log-driver=none",
                            "--tmpfs=/tmp:rw,nosuid,noexec,nodev,size=64m",
                            "--tmpfs=/workspace/agent:rw,noexec,nodev,nosuid,size=16m,nr_inodes=512,uid=10001,gid=10001",
                            "--mount",
                            "type=volume,src=" + volume + ",dst=/workspace/shared,volume-nocopy",
                            IMAGE,
                        ],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                    )
                )
                cleanup.callback(docker, "rm", "-f", name, check=False)
            worker = agents[key]
            worker.stdin.write(json.dumps(packet["packet"]).encode() + b"\n")
            worker.stdin.flush()
            sys.stdout.buffer.write(line(worker.stdout))
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # No prompts, credentials or tool responses in service logs.
        sys.exit(1)
