# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Offline release checks. The workflow exercises the actual image on both platforms."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from agentleak import __version__

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.load((ROOT / ".github/workflows/image.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
BUILD = WORKFLOW["jobs"]["build"]


def test_tag_only_publication_after_smoke() -> None:
    assert WORKFLOW["on"]["push"]["tags"] == ["v*"]
    assert {"Dockerfile", ".github/workflows/image.yml"} <= set(
        WORKFLOW["on"]["pull_request"]["paths"]
    )
    assert WORKFLOW["permissions"] == {}
    assert BUILD["permissions"] == {"contents": "read"}
    for step in BUILD["steps"]:
        if "uses" in step:
            assert re.fullmatch(r".+@[0-9a-f]{40}", step["uses"])
    commands = "\n".join(step.get("run", "") for step in BUILD["steps"])
    for flag in ("linux/amd64,linux/arm64", "--provenance=mode=max", "--sbom=true"):
        assert flag in commands
    assert "--push" not in commands and "login" not in commands
    publish = WORKFLOW["jobs"]["publish"]
    assert publish["needs"] == "build"
    assert "github.event_name == 'push'" in publish["if"]
    assert publish["permissions"] == {"actions": "read", "packages": "write"}
    release = publish["steps"][0]["run"]
    assert 'for tag in "${GITHUB_REF_NAME#v}" latest' in release
    assert "copy --all --preserve-digests oci-archive:image.tar" in release
    assert "ghcr.io/yagobski/agentleak:$tag" in release


@pytest.mark.parametrize("event,tag,ok", [
    ("push", f"v{__version__}", True), ("push", "vwrong", False), ("pull_request", "1/merge", True),
])
def test_version_guard(event: str, tag: str, ok: bool, tmp_path: Path) -> None:
    import sys

    if sys.version_info < (3, 11):
        pytest.skip("The Ubuntu runner uses Python with tomllib")
    env_file = tmp_path / "env"
    env = dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_REF_NAME=tag, GITHUB_ENV=str(env_file))
    command = BUILD["steps"][1]["run"].replace("python3 -c", '"$PYTHON" -c')
    result = subprocess.run(["bash", "-ec", command], cwd=ROOT, env={**env, "PYTHON": sys.executable})
    assert (result.returncode == 0) is ok
    if ok:
        assert env_file.read_text(encoding="utf-8").strip() == f"VERSION={__version__}"


@pytest.mark.parametrize("fault", ["", "root", "version", "scenario"])
def test_smoke_stops_on_failure(fault: str) -> None:
    stubs = """
    skopeo() { :; }
    docker() {
      case "$*" in
        *"id -u") if [ "$FAULT" = root ]; then echo 0; else echo 10001; fi ;;
        *"agentleak version") if [ "$FAULT" = version ]; then echo wrong; else echo "agentleak $VERSION"; fi ;;
        *"agentleak run --scenario healthcare_clean_referral"*)
          echo "$*"
          test "$FAULT" != scenario ;;
        *) return 2 ;;
      esac
    }
    """
    command = next(step["run"] for step in BUILD["steps"] if "run_image" in step.get("run", ""))
    result = subprocess.run(
        ["bash", "-ec", stubs + command], capture_output=True, text=True,
        env=dict(os.environ, FAULT=fault, VERSION=__version__),
    )
    assert (result.returncode == 0) == (not fault)
    if not fault:
        assert "linux/amd64" in result.stdout and "linux/arm64" in result.stdout


def test_image_defaults_and_wheel_inputs() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "node:24-alpine" in dockerfile
    assert "USER agentleak" in dockerfile and "ENTRYPOINT" not in dockerfile
    assert json.loads(dockerfile.split("\nCMD ")[-1])[:4] == ["python", "-m", "agentleak", "serve"]
    for path in ("src/pytest_agentleak.py", "LICENSES/", ".reuse/dep5"):
        assert f"COPY {path} " in dockerfile
