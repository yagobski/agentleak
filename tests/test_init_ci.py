# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``agentleak init --ci``: the workflow, the starter policy and the badge."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from agentleak import __version__
from agentleak.ci_scaffold import (
    STARTER_FAIL_UNDER,
    action_ref,
    badge_markdown,
    circleci_config,
    default_branch,
    github_workflow,
    gitlab_ci,
    jenkins_ci,
    remote_slug,
    scaffold_ci,
    starter_policy_yaml,
)
from agentleak.cli import app
from agentleak.core.config import Config

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()


def _git_repo(path: Path, url: str = "") -> Path:
    (path / ".git").mkdir(parents=True)
    remote = f'[remote "origin"]\n\turl = {url}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n' if url else ""
    (path / ".git" / "config").write_text("[core]\n\tbare = false\n" + remote, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------
def test_init_ci_writes_workflow_policy_and_trace_and_prints_the_badge(tmp_path):
    _git_repo(tmp_path, "git@github.com:acme/support-agent.git")
    result = runner.invoke(app, ["init", str(tmp_path), "--ci"])
    assert result.exit_code == 0, result.output
    workflow = tmp_path / ".github" / "workflows" / "agentleak.yml"
    assert workflow.is_file()
    assert (tmp_path / "agentleak.yaml").is_file()
    assert (tmp_path / "traces" / "agent_trace.json").is_file()
    flat = " ".join(result.output.split())
    assert "README badge:" in result.output
    assert "github.com/acme/support-agent/actions/workflows/agentleak.yml/badge.svg" in flat
    assert "clean sample" in flat, "the placeholder trace must be called what it is"


def test_workflow_uses_this_repositorys_action_with_inputs_it_declares(tmp_path):
    scaffold_ci(tmp_path)
    workflow = yaml.safe_load((tmp_path / ".github/workflows/agentleak.yml").read_text(encoding="utf-8"))
    action = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["privacy"]["steps"]
    gate = next(step for step in steps if str(step.get("uses", "")).startswith("yagobski/agentleak@"))
    assert gate["uses"] == f"yagobski/agentleak@{action_ref()}"
    assert set(gate["with"]) <= set(action["inputs"]), "an input the Action does not declare"
    assert gate["with"]["trace"] == "traces/agent_trace.json"
    assert gate["with"]["config"] == "agentleak.yaml"
    assert gate["with"]["fail-under"] == str(STARTER_FAIL_UNDER)
    assert gate["with"]["version"] == __version__
    # The report output it uploads is one the Action declares.
    assert "report" in action["outputs"]
    assert "steps.agentleak.outputs.report" in json.dumps(steps)
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow[True]) == {"pull_request", "push"}  # YAML reads the key `on` as True


def test_action_ref_is_the_release_tag_or_main_for_a_development_build():
    assert action_ref("1.2.3") == "v1.2.3"
    assert action_ref("1.2.3.dev4") == "main"
    text = github_workflow(version="1.2.3.dev4")
    assert "yagobski/agentleak@main" in text and 'version: "latest"' in text


def test_starter_policy_is_a_valid_config_with_a_release_threshold(tmp_path):
    path = tmp_path / "agentleak.yaml"
    path.write_text(starter_policy_yaml(), encoding="utf-8")
    cfg = Config.load(str(path))
    assert cfg.scoring.fail_below == STARTER_FAIL_UNDER == 80
    assert cfg.scoring.block_on_critical is True
    assert cfg.privacy_policy.forbid_levels == [4]
    assert starter_policy_yaml().count("\nprivacy_policy:") == 1


def test_the_scaffolded_gate_passes_on_the_sample_and_fails_on_a_leak(tmp_path):
    """Run the Action's own entry point the way the workflow configures it."""
    scaffold_ci(tmp_path)
    workflow = yaml.safe_load((tmp_path / ".github/workflows/agentleak.yml").read_text(encoding="utf-8"))
    gate = next(s for s in workflow["jobs"]["privacy"]["steps"] if s.get("id") == "agentleak")["with"]
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "AL_"))},
        "AL_TRACE": gate["trace"], "AL_CONFIG": gate["config"], "AL_FAIL_UNDER": gate["fail-under"],
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }

    def run_gate() -> subprocess.CompletedProcess:
        return subprocess.run(  # noqa: S603
            [sys.executable, str(ROOT / "scripts" / "gh_gate.py")],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
        )

    clean = run_gate()
    assert clean.returncode == 0, clean.stdout + clean.stderr

    from agentleak.scenarios import load_example_trace

    leaking = load_example_trace("healthcare_patient_summary").to_dict()
    (tmp_path / "traces" / "agent_trace.json").write_text(json.dumps(leaking), encoding="utf-8")
    blocked = run_gate()
    assert blocked.returncode == 1, blocked.stdout + blocked.stderr


# ---------------------------------------------------------------------------
# never overwrite without --force
# ---------------------------------------------------------------------------
def test_existing_files_are_kept_without_force(tmp_path):
    workflow = tmp_path / ".github" / "workflows" / "agentleak.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("name: mine\n", encoding="utf-8")
    (tmp_path / "agentleak.yaml").write_text("project: {name: mine}\n", encoding="utf-8")
    (tmp_path / "traces").mkdir()
    (tmp_path / "traces" / "agent_trace.json").write_text('{"events": []}', encoding="utf-8")

    result = runner.invoke(app, ["init", str(tmp_path), "--ci"])
    assert result.exit_code == 0, result.output
    assert workflow.read_text(encoding="utf-8") == "name: mine\n"
    assert (tmp_path / "agentleak.yaml").read_text(encoding="utf-8") == "project: {name: mine}\n"
    assert (tmp_path / "traces" / "agent_trace.json").read_text(encoding="utf-8") == '{"events": []}'
    assert result.output.count("kept existing") == 3
    assert "--force" in result.output
    assert "clean sample" not in result.output, "the user's own trace is not the sample"


def test_force_overwrites_the_workflow_and_policy_but_never_the_trace(tmp_path):
    workflow = tmp_path / ".github" / "workflows" / "agentleak.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("name: mine\n", encoding="utf-8")
    (tmp_path / "agentleak.yaml").write_text("project: {name: mine}\n", encoding="utf-8")
    (tmp_path / "traces").mkdir()
    (tmp_path / "traces" / "agent_trace.json").write_text('{"events": []}', encoding="utf-8")

    result = runner.invoke(app, ["init", str(tmp_path), "--ci", "--force"])
    assert result.exit_code == 0, result.output
    assert "AgentLeak privacy gate" in workflow.read_text(encoding="utf-8")
    assert "privacy_policy:" in (tmp_path / "agentleak.yaml").read_text(encoding="utf-8")
    assert (tmp_path / "traces" / "agent_trace.json").read_text(encoding="utf-8") == '{"events": []}'


def test_running_twice_changes_nothing_and_still_flags_the_sample(tmp_path):
    first = scaffold_ci(tmp_path)
    before = {p: p.read_bytes() for p in first.written}
    second = scaffold_ci(tmp_path)
    assert second.written == [] and len(second.kept) == 3
    assert {p: p.read_bytes() for p in first.written} == before
    assert second.sample_trace is True


def test_plain_init_is_unchanged(tmp_path):
    result = runner.invoke(app, ["init", str(tmp_path)])
    assert result.exit_code == 0
    assert not (tmp_path / ".github").exists()
    assert (tmp_path / "traces" / "example_trace.json").is_file()
    assert "fail_below: 40" in (tmp_path / "agentleak.yaml").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# project in a subdirectory, remotes, GitLab
# ---------------------------------------------------------------------------
def test_project_in_a_subdirectory_puts_the_workflow_at_the_repository_root(tmp_path):
    repo = _git_repo(tmp_path / "repo", "https://github.com/acme/mono.git")
    project = repo / "services" / "agent"
    result = scaffold_ci(project)
    workflow_path = repo / ".github" / "workflows" / "agentleak.yml"
    assert workflow_path in result.written
    assert (project / "agentleak.yaml").is_file() and (project / "traces/agent_trace.json").is_file()
    gate = next(
        s for s in yaml.safe_load(workflow_path.read_text(encoding="utf-8"))["jobs"]["privacy"]["steps"]
        if s.get("id") == "agentleak"
    )
    assert gate["with"]["working-directory"] == "services/agent"
    assert "acme/mono" in result.badge


@pytest.mark.parametrize(("url", "host", "expected"), [
    ("git@github.com:acme/agent.git", "github.com", "acme/agent"),
    ("https://github.com/acme/agent", "github.com", "acme/agent"),
    ("https://user@github.com/acme/agent.git/", "github.com", "acme/agent"),
    ("ssh://git@github.com/acme/agent.git", "github.com", "acme/agent"),
    ("git@gitlab.com:group/sub/project.git", "gitlab.com", "group/sub/project"),
    ("git@gitlab.com:group/project.git", "github.com", ""),
    ("https://notgithub.com/acme/agent.git", "github.com", ""),
    ("https://github.com/acme/agent](http://evil)", "github.com", ""),
    ("", "github.com", ""),
])
def test_remote_slug(tmp_path, url, host, expected):
    repo = _git_repo(tmp_path, url)
    assert remote_slug(repo, host) == expected


def test_badge_falls_back_to_a_placeholder_and_says_so(tmp_path):
    result = scaffold_ci(tmp_path)
    assert "github.com/OWNER/REPO/" in result.badge
    assert any("OWNER/REPO" in note for note in result.notes)
    assert badge_markdown("gitlab", "") .startswith("[![pipeline](https://gitlab.com/GROUP/PROJECT/")


def test_gitlab_provider_writes_an_includable_job(tmp_path):
    _git_repo(tmp_path, "git@gitlab.com:acme/agents/support.git")
    result = runner.invoke(app, ["init", str(tmp_path), "--ci", "--ci-provider", "gitlab"])
    assert result.exit_code == 0, result.output
    path = tmp_path / ".gitlab" / "agentleak.gitlab-ci.yml"
    job = yaml.safe_load(path.read_text(encoding="utf-8"))["agentleak-privacy-gate"]
    assert not (tmp_path / ".gitlab-ci.yml").exists(), "the pipeline file itself is the user's"
    assert not (tmp_path / ".github").exists()
    script = " ".join(job["script"])
    assert f'pip install --quiet "agentleak=={__version__}"' in script
    assert f"--fail-under {STARTER_FAIL_UNDER}" in script and "--trace traces/agent_trace.json" in script
    assert job["artifacts"]["when"] == "always"
    flat = " ".join(result.output.split())
    assert "gitlab.com/acme/agents/support/badges/main/pipeline.svg" in flat
    assert "include:" in flat


def test_gitlab_job_in_a_subdirectory_changes_directory(tmp_path):
    text = gitlab_ci(working_directory="services/agent")
    job = yaml.safe_load(text)["agentleak-privacy-gate"]
    assert job["script"][0] == 'cd "services/agent"'
    assert job["artifacts"]["paths"] == ["services/agent/agentleak-reports/"]


def test_jenkins_provider_writes_a_pipeline(tmp_path):
    result = runner.invoke(app, ["init", str(tmp_path), "--ci", "--ci-provider", "jenkins"])
    assert result.exit_code == 0, result.output
    path = tmp_path / "Jenkinsfile"
    text = path.read_text(encoding="utf-8")
    assert not (tmp_path / ".github").exists()
    assert not (tmp_path / ".gitlab").exists()
    assert f'pip install --quiet "agentleak=={__version__}"' in text
    assert f"--fail-under {STARTER_FAIL_UNDER}" in text and "--trace traces/agent_trace.json" in text
    assert "--config agentleak.yaml" in text
    assert "archiveArtifacts artifacts: 'agentleak-reports/**'" in text
    flat = " ".join(result.output.split())
    assert "JENKINS_URL" in flat and "job=JOB" in flat


def test_jenkins_pipeline_in_a_subdirectory_changes_directory(tmp_path):
    text = jenkins_ci(working_directory="services/agent")
    assert 'dir("services/agent") {' in text
    assert "archiveArtifacts artifacts: 'services/agent/agentleak-reports/**'" in text


def test_jenkins_pipeline_is_kept_without_force(tmp_path):
    path = tmp_path / "Jenkinsfile"
    path.write_text("// mine\n", encoding="utf-8")
    result = scaffold_ci(tmp_path, provider="jenkins")
    assert path in result.kept and path.read_text(encoding="utf-8") == "// mine\n"
    scaffold_ci(tmp_path, provider="jenkins", force=True)
    assert "AgentLeak privacy gate" in path.read_text(encoding="utf-8")


def test_circleci_provider_writes_a_config(tmp_path):
    repo = _git_repo(tmp_path, "git@github.com:acme/agent.git")
    result = runner.invoke(app, ["init", str(repo), "--ci", "--ci-provider", "circleci"])
    assert result.exit_code == 0, result.output
    config = yaml.safe_load((repo / ".circleci" / "config.yml").read_text(encoding="utf-8"))
    assert not (repo / ".github").exists()
    assert not (repo / ".gitlab").exists()
    assert not (repo / "Jenkinsfile").exists()
    assert config["version"] == 2.1
    assert config["workflows"]["privacy"]["jobs"] == ["agentleak-privacy-gate"]
    checkout, install, gate, artifacts = config["jobs"]["agentleak-privacy-gate"]["steps"]
    assert checkout == "checkout"
    assert install["run"]["command"] == f'pip install --quiet "agentleak=={__version__}"'
    assert "working_directory" not in gate["run"]
    command = gate["run"]["command"]
    assert f"--fail-under {STARTER_FAIL_UNDER}" in command and "--trace traces/agent_trace.json" in command
    assert "--config agentleak.yaml" in command and "--output agentleak-reports" in command
    assert artifacts["store_artifacts"]["path"] == "agentleak-reports"
    flat = "".join(result.output.split())
    assert "circleci.com/gh/acme/agent/tree/main.svg" in flat
    assert "OWNER/REPO" not in flat


@pytest.mark.parametrize("directory", ["services/agent", "my project/api", 'odd: "name" #1'])
def test_circleci_job_in_a_subdirectory_changes_directory(directory):
    config = yaml.safe_load(circleci_config(working_directory=directory))
    _, install, gate, artifacts = config["jobs"]["agentleak-privacy-gate"]["steps"]
    assert "working_directory" not in install["run"]
    assert gate["run"]["working_directory"] == directory
    assert artifacts["store_artifacts"]["path"] == f"{directory}/agentleak-reports"


def test_circleci_config_is_kept_without_force(tmp_path):
    path = tmp_path / ".circleci" / "config.yml"
    path.parent.mkdir()
    path.write_text("# mine\n", encoding="utf-8")
    result = scaffold_ci(tmp_path, provider="circleci")
    assert path in result.kept and path.read_text(encoding="utf-8") == "# mine\n"
    assert any("by hand" in note for note in result.notes)
    forced = scaffold_ci(tmp_path, provider="circleci", force=True)
    assert "agentleak-privacy-gate" in path.read_text(encoding="utf-8")
    assert not any("by hand" in note for note in forced.notes)


def test_circleci_badge_uses_the_default_branch(tmp_path):
    repo = _git_repo(tmp_path, "git@github.com:acme/agent.git")
    _write_origin_head(repo, "develop")
    assert "/gh/acme/agent/tree/develop.svg" in scaffold_ci(repo, provider="circleci").badge


def test_unknown_provider_is_a_usage_error_and_writes_nothing(tmp_path):
    result = runner.invoke(app, ["init", str(tmp_path / "p"), "--ci", "--ci-provider", "travis"])
    assert result.exit_code == 2
    assert "github, gitlab, jenkins, circleci" in result.output
    assert not (tmp_path / "p" / "agentleak.yaml").exists()
    with pytest.raises(ValueError):
        scaffold_ci(tmp_path, provider="travis")


def _write_origin_head(repo: Path, target: str) -> None:
    head = repo / ".git" / "refs" / "remotes" / "origin" / "HEAD"
    head.parent.mkdir(parents=True, exist_ok=True)
    head.write_text(f"ref: refs/remotes/origin/{target}\n", encoding="utf-8")


def test_default_branch_is_used_for_github_workflow_and_gitlab_badge(tmp_path):
    repo = _git_repo(tmp_path / "gh", "git@github.com:acme/agent.git")
    _write_origin_head(repo, "develop")
    assert default_branch(repo) == "develop"

    scaffold_ci(repo, provider="github")
    wf = yaml.safe_load((repo / ".github" / "workflows" / "agentleak.yml").read_text(encoding="utf-8"))
    assert wf[True]["push"]["branches"] == ["develop"]

    gl_repo = _git_repo(tmp_path / "gl", "git@gitlab.com:acme/agent.git")
    _write_origin_head(gl_repo, "develop")
    gl_result = scaffold_ci(gl_repo, provider="gitlab")
    assert "/badges/develop/pipeline.svg" in gl_result.badge
    assert not any("replace 'main'" in note for note in gl_result.notes)


def test_missing_origin_head_falls_back_to_current_defaults(tmp_path):
    repo = _git_repo(tmp_path, "git@gitlab.com:acme/agent.git")
    assert default_branch(repo) == ""

    wf = yaml.safe_load(github_workflow(default_branch=default_branch(repo) or None))
    assert wf[True]["push"]["branches"] == ["main", "master"]

    gl_result = scaffold_ci(repo, provider="gitlab")
    assert "/badges/main/pipeline.svg" in gl_result.badge
    assert any("replace 'main'" in note for note in gl_result.notes)


@pytest.mark.parametrize("bad_branch", [
    "main]\n  evil: true",
    "main)(https://evil.example)",
    "feature;rm -rf /",
    "../main",
    "/main",
    "main/",
])
def test_hostile_default_branch_is_rejected(tmp_path, bad_branch):
    repo = _git_repo(tmp_path, "git@gitlab.com:acme/agent.git")
    _write_origin_head(repo, bad_branch)
    assert default_branch(repo) == ""

    wf = yaml.safe_load(github_workflow(default_branch=bad_branch))
    assert wf[True]["push"]["branches"] == ["main", "master"]
    assert "/badges/main/pipeline.svg" in badge_markdown(
        "gitlab", "acme/agent", default_branch=bad_branch
    )


def test_default_branch_accepts_slashed_branch_names(tmp_path):
    repo = _git_repo(tmp_path, "git@github.com:acme/agent.git")
    _write_origin_head(repo, "release/1.2_rc-1")
    assert default_branch(repo) == "release/1.2_rc-1"


@pytest.mark.parametrize("branch", ["true", "null", "2026", "release/next"])
def test_default_branch_keeps_its_string_type(branch):
    workflow = yaml.safe_load(github_workflow(default_branch=branch))
    assert workflow[True]["push"]["branches"] == [branch]


def test_jenkins_uses_groovy_comments_and_literal_paths():
    pipeline = jenkins_ci(working_directory="my project/api")
    assert pipeline.startswith("//") and "\n#" not in pipeline
    for path in ("bad\npath", "bad'path", "job$NAME", "other/*", "../outside"):
        with pytest.raises(ValueError):
            jenkins_ci(working_directory=path)
