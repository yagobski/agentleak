# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""``agentleak init --ci``: write a ready CI privacy gate for a repository.

Three things, none of which overwrites an existing file unless ``force`` is
set (and a trace is never overwritten at all):

* the CI definition: ``.github/workflows/agentleak.yml`` for GitHub Actions,
  using this project's own Action, ``.gitlab/agentleak.gitlab-ci.yml`` for
  GitLab CI, a ``Jenkinsfile`` for Jenkins, or ``.circleci/config.yml`` for
  CircleCI;
* a starter policy, ``agentleak.yaml``, with a release threshold;
* a sample trace at ``traces/agent_trace.json`` so that the first pipeline
  runs. It is a clean sample: until it is replaced by a trace captured from
  the user's agent, the gate tests nothing of theirs, and every message this
  module prints says so.

Everything is plain text assembled here; nothing is fetched.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .core.config import DEFAULT_CONFIG_YAML

PROVIDERS = ("github", "gitlab", "jenkins", "circleci")

#: Score under which the starter policy fails a build.
STARTER_FAIL_UNDER = 80

ACTION_REPOSITORY = "yagobski/agentleak"
DOCS_URL = "https://github.com/yagobski/agentleak/blob/main/docs/ci-gate.md"

TRACE_RELATIVE = "traces/agent_trace.json"
CONFIG_NAME = "agentleak.yaml"
#: The bundled clean control used as the placeholder trace.
SAMPLE_SCENARIO = "healthcare_clean_referral"

_RELEASE_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+$")
_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")


@dataclass
class ScaffoldResult:
    provider: str
    written: list[Path] = field(default_factory=list)
    kept: list[Path] = field(default_factory=list)
    #: Markdown to paste in the README.
    badge: str = ""
    #: Lines to show after the file list.
    notes: list[str] = field(default_factory=list)
    #: True when the trace in place is the placeholder written by this module.
    sample_trace: bool = False


def starter_policy_yaml() -> str:
    """The default configuration with a CI threshold and one hard assertion."""
    text = DEFAULT_CONFIG_YAML.replace(
        "  fail_below: 40\n", f"  fail_below: {STARTER_FAIL_UNDER}\n", 1
    )
    if f"fail_below: {STARTER_FAIL_UNDER}" not in text:  # pragma: no cover - guards a template change
        raise RuntimeError("DEFAULT_CONFIG_YAML no longer has the fail_below line init --ci edits")
    return text + (
        "\n"
        "# CI policy: what fails the build besides the score threshold above.\n"
        "# Level 4 is health data, government identifiers, card and bank numbers,\n"
        "# and credentials. See docs/configuration.md for the other assertions\n"
        "# (max_findings, forbid_channels, forbid_data_types, flows).\n"
        "privacy_policy:\n"
        "  forbid_levels: [4]\n"
    )


def action_ref(version: str = __version__) -> str:
    """The Action ref matching ``version``: its release tag, or ``main`` for a
    development build that has no tag."""
    return f"v{version}" if _RELEASE_RE.match(version) else "main"


def _version_input(version: str) -> str:
    return version if _RELEASE_RE.match(version) else "latest"


def find_git_root(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def remote_slug(git_root: Path | None, host: str) -> str:
    """``owner/repo`` (or ``group/sub/project``) of the ``origin`` remote on
    ``host``, read from ``.git/config``; ``""`` when it cannot be told."""
    if git_root is None:
        return ""
    config = git_root / ".git" / "config"
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    section = re.search(r'\[remote "origin"\](.*?)(?=^\[|\Z)', text, re.S | re.M)
    if not section:
        return ""
    url = re.search(r"^\s*url\s*=\s*(\S+)\s*$", section.group(1), re.M)
    if not url:
        return ""
    match = re.search(
        rf"(?:^|[@/]){re.escape(host)}[:/](?P<slug>[^\s?#]+?)(?:\.git)?/?$", url.group(1)
    )
    slug = match.group("slug") if match else ""
    # The slug goes into Markdown the user pastes: accept only path characters.
    return slug if _SAFE_SLUG_RE.match(slug) else ""


#: Third-party actions of the generated workflow, pinned by commit SHA (a tag
#: can be moved to other code, a commit cannot). The tag each SHA was read
#: from is kept as a comment, which is the form Dependabot and Renovate update.
CHECKOUT_ACTION = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1"
UPLOAD_ARTIFACT_ACTION = (
    "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9  # v7.0.2"
)


def _safe_branch(name: str | None) -> str:
    if not name or not _SAFE_BRANCH_RE.fullmatch(name) or ".." in name:
        return ""
    if name.startswith("/") or name.endswith("/"):
        return ""
    return name


def default_branch(git_root: Path | None) -> str:
    """The default branch of ``origin`` from ``.git/refs/remotes/origin/HEAD``,
    or ``""`` when the file is absent, unreadable, or holds an unsafe name."""
    if git_root is None:
        return ""
    head_ref = git_root / ".git" / "refs" / "remotes" / "origin" / "HEAD"
    try:
        text = head_ref.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    prefix = "ref: refs/remotes/origin/"
    if not text.startswith(prefix):
        return ""
    return _safe_branch(text[len(prefix):].strip())


def github_workflow(
    *,
    working_directory: str = ".",
    version: str = __version__,
    default_branch: str | None = None,
) -> str:
    workdir = (
        f"          working-directory: {json.dumps(working_directory)}\n"
        if working_directory not in ("", ".") else ""
    )
    prefix = "" if working_directory in ("", ".") else working_directory.rstrip("/") + "/"
    branch = _safe_branch(default_branch)
    branches = json.dumps([branch]) if branch else "[main, master]"
    return f"""\
# Written by `agentleak init --ci` (AgentLeak {version}).
# Guide: {DOCS_URL}
#
# The gate analyzes {prefix}{TRACE_RELATIVE}. As written by `init --ci` that
# file is a clean sample, so this workflow passes without testing your agent.
# Make the step marked TODO produce a trace from your agent, or commit one
# captured from a test run.
name: AgentLeak privacy gate

on:
  pull_request:
  push:
    branches: {branches}

permissions:
  contents: read

jobs:
  privacy:
    runs-on: ubuntu-latest
    steps:
      - uses: {CHECKOUT_ACTION}
        with:
          persist-credentials: false

      # TODO: run your agent's tests here so that they write the trace, for
      # example with the pytest plugin (`pip install agentleak`, then a test
      # that uses the `agentleak_run` fixture) or `agentleak.capture()`.

      - name: AgentLeak privacy gate
        id: agentleak
        # A release tag. Pin the commit SHA of that tag for stricter control.
        uses: {ACTION_REPOSITORY}@{action_ref(version)}
        with:
          version: "{_version_input(version)}"
          trace: {TRACE_RELATIVE}
          config: {CONFIG_NAME}
          fail-under: "{STARTER_FAIL_UNDER}"
{workdir}
      - name: Keep the report
        if: always() && steps.agentleak.outputs.report != ''
        uses: {UPLOAD_ARTIFACT_ACTION}
        with:
          name: agentleak-report
          path: ${{{{ steps.agentleak.outputs.report }}}}
"""


def gitlab_ci(*, working_directory: str = ".", version: str = __version__) -> str:
    pin = f"agentleak=={version}" if _RELEASE_RE.match(version) else "agentleak"
    cd = "" if working_directory in ("", ".") else f"    - cd {json.dumps(working_directory)}\n"
    prefix = "" if working_directory in ("", ".") else working_directory.rstrip("/") + "/"
    return f"""\
# Written by `agentleak init --ci --ci-provider gitlab` (AgentLeak {version}).
# Guide: {DOCS_URL}
#
# Add this file to your pipeline from .gitlab-ci.yml:
#
#   include:
#     - local: .gitlab/agentleak.gitlab-ci.yml
#
# The gate analyzes {prefix}{TRACE_RELATIVE}. As written by `init --ci` that
# file is a clean sample, so this job passes without testing your agent.
# Produce the trace from your agent's tests in an earlier job or in
# `before_script`, or commit one captured from a test run.
agentleak-privacy-gate:
  image: python:3.12-slim
  stage: test
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
  script:
{cd}    - pip install --quiet "{pin}"
    - agentleak run --trace {TRACE_RELATIVE} --config {CONFIG_NAME} --fail-under {STARTER_FAIL_UNDER} --format json,markdown --output agentleak-reports
  artifacts:
    when: always
    expire_in: 30 days
    paths:
      - {prefix}agentleak-reports/
"""


def jenkins_ci(*, working_directory: str = ".", version: str = __version__) -> str:
    # The path is used in Groovy, a comment and an Ant archive pattern.
    if (not re.fullmatch(r"[A-Za-z0-9_. /-]+", working_directory)
            or working_directory.startswith("/") or ".." in working_directory.split("/")):
        raise ValueError("Jenkins needs a relative directory with letters, digits, spaces, '.', '_' or '-'.")
    pin = f"agentleak=={version}" if _RELEASE_RE.match(version) else "agentleak"
    prefix = "" if working_directory in ("", ".") else working_directory.rstrip("/") + "/"
    in_subdir = working_directory not in ("", ".")
    open_dir = f"        dir({json.dumps(working_directory)}) {{\n" if in_subdir else ""
    close_dir = "        }\n" if in_subdir else ""
    indent = "          " if in_subdir else "        "
    return f"""\
// Written by `agentleak init --ci --ci-provider jenkins` (AgentLeak {version}).
// Guide: {DOCS_URL}
//
// The gate analyzes {prefix}{TRACE_RELATIVE}. As written by `init --ci` that
// file is a clean sample, so this pipeline passes without testing your agent.
// Produce the trace from your agent's tests in an earlier stage, or commit one
// captured from a test run.
pipeline {{
  agent {{ docker {{ image 'python:3.12-slim' }} }}
  stages {{
    stage('AgentLeak privacy gate') {{
      steps {{
{open_dir}{indent}sh 'pip install --quiet "{pin}"'
{indent}sh 'agentleak run --trace {TRACE_RELATIVE} --config {CONFIG_NAME} --fail-under {STARTER_FAIL_UNDER} --format json,markdown --output agentleak-reports'
{close_dir}      }}
    }}
  }}
  post {{
    always {{
      archiveArtifacts artifacts: '{prefix}agentleak-reports/**', allowEmptyArchive: true
    }}
  }}
}}
"""


def circleci_config(*, working_directory: str = ".", version: str = __version__) -> str:
    pin = f"agentleak=={version}" if _RELEASE_RE.match(version) else "agentleak"
    in_subdir = working_directory not in ("", ".")
    # Relative to the checkout, which is the job's own working directory.
    workdir = f"          working_directory: {json.dumps(working_directory)}\n" if in_subdir else ""
    prefix = working_directory.rstrip("/") + "/" if in_subdir else ""
    reports = json.dumps(f"{prefix}agentleak-reports")
    return f"""\
# Written by `agentleak init --ci --ci-provider circleci` (AgentLeak {version}).
# Guide: {DOCS_URL}
#
# The gate analyzes {prefix}{TRACE_RELATIVE}. As written by `init --ci` that
# file is a clean sample, so this job passes without testing your agent.
# Produce the trace from your agent's tests in a step before the gate, or
# commit one captured from a test run.
version: 2.1

jobs:
  agentleak-privacy-gate:
    docker:
      - image: cimg/python:3.12
    steps:
      - checkout
      - run:
          name: Install AgentLeak
          command: pip install --quiet "{pin}"
      - run:
          name: AgentLeak privacy gate
{workdir}          command: agentleak run --trace {TRACE_RELATIVE} --config {CONFIG_NAME} --fail-under {STARTER_FAIL_UNDER} --format json,markdown --output agentleak-reports
      - store_artifacts:
          path: {reports}
          destination: agentleak-reports

workflows:
  privacy:
    jobs:
      - agentleak-privacy-gate
"""


def badge_markdown(
    provider: str,
    slug: str,
    *,
    default_branch: str | None = None,
) -> str:
    if provider == "gitlab":
        project = slug or "GROUP/PROJECT"
        branch = _safe_branch(default_branch) or "main"
        base = f"https://gitlab.com/{project}"
        return f"[![pipeline]({base}/badges/{branch}/pipeline.svg)]({base}/-/pipelines)"
    if provider == "jenkins":
        return (
            "[![AgentLeak privacy gate](JENKINS_URL/buildStatus/icon?job=JOB)]"
            "(JENKINS_URL/job/JOB/)"
        )
    if provider == "circleci":
        project = slug or "OWNER/REPO"
        branch = _safe_branch(default_branch) or "main"
        return (
            f"[![CircleCI](https://circleci.com/gh/{project}/tree/{branch}.svg?style=svg)]"
            f"(https://circleci.com/gh/{project}/tree/{branch})"
        )
    repo = slug or "OWNER/REPO"
    url = f"https://github.com/{repo}/actions/workflows/agentleak.yml"
    return f"[![AgentLeak privacy gate]({url}/badge.svg)]({url})"


def _write(path: Path, text: str, *, force: bool, result: ScaffoldResult) -> bool:
    if path.exists() and not force:
        result.kept.append(path)
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    result.written.append(path)
    return True


def scaffold_ci(root: str | os.PathLike[str], *, provider: str = "github",
                force: bool = False) -> ScaffoldResult:
    """Write the CI gate files under ``root`` and return what happened.

    ``agentleak.yaml`` is written only if missing (or with ``force``): the
    caller, ``agentleak init``, owns that file and passes the same flag.
    """
    if provider not in PROVIDERS:
        raise ValueError(f"unknown CI provider {provider!r}; choose one of: {', '.join(PROVIDERS)}")
    project = Path(root).resolve()
    project.mkdir(parents=True, exist_ok=True)
    result = ScaffoldResult(provider=provider)

    git_root = find_git_root(project)
    ci_root = git_root or project
    workdir = "." if ci_root == project else project.relative_to(ci_root).as_posix()
    branch = default_branch(git_root)

    if provider == "github":
        target = ci_root / ".github" / "workflows" / "agentleak.yml"
        text = github_workflow(working_directory=workdir, default_branch=branch or None)
        host = "github.com"
    elif provider == "gitlab":
        target = ci_root / ".gitlab" / "agentleak.gitlab-ci.yml"
        text = gitlab_ci(working_directory=workdir)
        host = "gitlab.com"
    elif provider == "circleci":
        target = ci_root / ".circleci" / "config.yml"
        text = circleci_config(working_directory=workdir)
        host = "github.com"
    else:
        target = ci_root / "Jenkinsfile"
        text = jenkins_ci(working_directory=workdir)
        host = ""
    if not _write(target, text, force=force, result=result) and provider == "circleci":
        # CircleCI reads one file, so the gate cannot sit beside an existing pipeline.
        result.notes.append(
            "CircleCI reads only .circleci/config.yml: add the agentleak-privacy-gate job "
            "to it by hand, as shown in the guide."
        )

    _write(project / CONFIG_NAME, starter_policy_yaml(), force=force, result=result)

    # The trace is the user's as soon as they replace the sample: never
    # overwritten, with or without force.
    trace_path = project / TRACE_RELATIVE
    if trace_path.exists():
        result.kept.append(trace_path)
        result.sample_trace = _is_sample(trace_path)
    else:
        from .scenarios import load_example_trace

        sample = load_example_trace(SAMPLE_SCENARIO).to_dict()
        _write(trace_path, json.dumps(sample, indent=2) + "\n", force=False, result=result)
        result.sample_trace = True

    slug = remote_slug(git_root, host) if host else ""
    result.badge = badge_markdown(provider, slug, default_branch=branch or None)
    if provider == "jenkins":
        result.notes.append(
            "Replace JENKINS_URL and JOB in the badge with your Jenkins job's URL."
        )
    elif not slug:
        placeholder = "GROUP/PROJECT" if provider == "gitlab" else "OWNER/REPO"
        result.notes.append(f"Replace {placeholder} in the badge with your repository.")
    if provider == "gitlab":
        result.notes.append(
            "Add to .gitlab-ci.yml:  include: [{local: .gitlab/agentleak.gitlab-ci.yml}]"
        )
    if provider in ("gitlab", "circleci") and not branch:
        result.notes.append(
            "The badge shows the whole pipeline; replace 'main' if your default branch differs."
        )
    if result.sample_trace:
        result.notes.append(
            f"{TRACE_RELATIVE} is a clean sample, so the first run is green without testing "
            "your agent. Replace it with a trace captured from your agent."
        )
    return result


def _event_texts(trace: object) -> list[tuple[str, str]] | None:
    events = trace.get("events") if isinstance(trace, dict) else None
    if not isinstance(events, list):
        return None
    return [
        (str(e.get("channel")), str(e.get("content"))) for e in events if isinstance(e, dict)
    ]


def _is_sample(path: Path) -> bool:
    """True when the trace at ``path`` still has the placeholder's events
    (timestamps are set when the sample is written, so they are not compared)."""
    from .scenarios import load_example_trace

    try:
        current = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    sample = _event_texts(load_example_trace(SAMPLE_SCENARIO).to_dict())
    return sample is not None and _event_texts(current) == sample


def run_init_ci(root: str, *, provider: str = "github", force: bool = False) -> int:
    """The ``agentleak init --ci`` command: scaffold, then say what was done.
    Returns the process exit code (0, or 2 for an unknown provider)."""
    import typer

    from ._console import echo, secho

    provider = provider.strip().lower()
    if provider not in PROVIDERS:
        secho(
            f"✗ unknown CI provider '{provider}' (choose one of: {', '.join(PROVIDERS)}).",
            fg=typer.colors.RED,
        )
        return 2
    for sub in ("reports", "traces"):
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    try:
        result = scaffold_ci(root, provider=provider, force=force)
    except ValueError as exc:
        secho(str(exc), fg=typer.colors.RED, err=True)
        return 2

    for path in result.written:
        secho(f"✓ wrote {path}", fg=typer.colors.GREEN)
    for path in result.kept:
        why = "" if path.name == "agent_trace.json" else " (use --force to overwrite)"
        secho(f"! kept existing {path}{why}", fg=typer.colors.YELLOW)
    for note in result.notes:
        secho(f"! {note}", fg=typer.colors.YELLOW)

    echo("")
    echo("README badge:")
    echo(f"  {result.badge}")
    echo("")
    echo("Next steps:")
    echo(f"  agentleak run --trace {TRACE_RELATIVE} --config {CONFIG_NAME}   # the same check, locally")
    echo("  commit the files above and open a pull request")
    echo(f"  guide: {DOCS_URL}")
    return 0


__all__ = [
    "PROVIDERS",
    "STARTER_FAIL_UNDER",
    "ScaffoldResult",
    "action_ref",
    "badge_markdown",
    "circleci_config",
    "default_branch",
    "find_git_root",
    "github_workflow",
    "gitlab_ci",
    "jenkins_ci",
    "remote_slug",
    "run_init_ci",
    "scaffold_ci",
    "starter_policy_yaml",
]
