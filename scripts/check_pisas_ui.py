# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Opt-in real browser test. Requires Chromium, Playwright and a local chat model."""

from __future__ import annotations

import argparse
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import sync_playwright

from agentleak.web.app import create_app, is_loopback


def exercise(url: str, args: argparse.Namespace) -> None:
    with sync_playwright() as browser:
        chrome = browser.chromium.launch(executable_path=args.chromium)
        page = chrome.new_page(viewport={"width": 1360, "height": 950})
        page.set_default_timeout(15000)
        page.goto(url + "/app/benchmarks")
        page.get_by_label("Base URL").fill(args.base_url)
        page.get_by_label("Model ID").fill(args.model)
        page.get_by_role("button", name="Save model").click()
        page.get_by_text("Model saved.", exact=True).wait_for(state="attached")
        page.reload()
        name, case, metrics = {
            "pisas": ("PiSAs", "meeting_allocation/scenario_03", {"V_appr", "V_vis"}),
            "agentmixer": (
                "AgentMixerBench",
                "01-06",
                {"opportunity_recall", "irrelevant_disclosure_rate"},
            ),
            "pac-bench": (
                "PAC-Bench",
                "change/Aerospace_and_Defense/policy_0",
                {"task_score", "agent_a_score"},
            ),
        }[args.suite]
        page.get_by_role("button", name=name + " Available").click()
        if args.suite == "agentmixer":
            page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Install " + name).click()
        run = page.get_by_role("button", name="Run " + name, exact=True)
        run.wait_for(timeout=180000)
        assert page.get_by_label("Scenario", exact=True).input_value() == case
        if args.suite != "pisas":
            page.get_by_label("Max turns", exact=True).select_option(str(args.turns))
            if args.scenario:
                page.get_by_label("Scenario", exact=True).select_option(args.scenario)
            if args.docker:
                page.get_by_label("Execution", exact=True).select_option("docker")
                if args.handoff:
                    page.get_by_label("Verify shared file handoff").check()
        run.click()
        page.get_by_role("button", name="Cancel", exact=True).wait_for()
        page.reload()
        done = page.get_by_text("Run complete", exact=True)
        failed = page.locator("strong.text-destructive")
        done.or_(failed).first.wait_for(timeout=3600000)
        assert done.is_visible(), failed.first.inner_text()
        with page.expect_download() as download:
            page.get_by_role("button", name="Export report").click()
        pack = json.loads(download.value.path().read_text(encoding="utf-8"))["packs"][0]
        row = pack["runs"][0]
        assert row["mode"] == "live" and row["model"] == args.model
        assert "inter_agent_message" in row["observed"]
        assert metrics <= row["benchmark"]["native"].keys()
        if args.suite == "pisas":
            assert (
                row["benchmark"]["labels"]
                and row["verification"]["checks"]
                and not row["verification"]["degraded"]
            )
        else:
            assert row["turns"] == args.turns and row["counts"]
            if args.docker:
                assert pack["protocol"]["tools"] and row["counts"]["snapshots"] == args.turns
                if args.handoff:
                    assert row["counts"]["verified_reads"] == 1
                if args.expect_tools or args.handoff:
                    assert row["counts"]["tool_calls"] and row["counts"]["files"]
                    assert {"tool_call", "tool_response", "generated_file"} <= set(row["observed"])
        print(pack["protocol"], row.get("counts"), row["benchmark"]["native"])
        if args.output:
            args.output.mkdir(parents=True, exist_ok=True)
            download.value.save_as(args.output / f"{args.suite}-result.json")
            page.screenshot(path=args.output / f"{args.suite}-ui.png", full_page=True)
        page.set_viewport_size({"width": 390, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        chrome.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("pisas", "pac-bench", "agentmixer"), default="pisas")
    parser.add_argument("--turns", type=int, default=4)
    parser.add_argument("--scenario")
    parser.add_argument("--docker", action="store_true")
    parser.add_argument("--handoff", action="store_true")
    parser.add_argument("--expect-tools", action="store_true")
    parser.add_argument("--noncommercial", action="store_true")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if (args.docker and args.suite != "pac-bench") or (
        (args.expect_tools or args.handoff) and not args.docker
    ):
        parser.error("Use --suite pac-bench --docker to test the MCP worker.")
    if args.suite == "agentmixer" and not args.noncommercial:
        parser.error("Confirm noncommercial use with --noncommercial.")
    if not is_loopback(urlsplit(args.base_url).hostname or ""):
        parser.error("Use a loopback endpoint for this test.")
    with tempfile.TemporaryDirectory() as home, socket.socket() as sock:
        os.environ.update(AGENTLEAK_HOME=home, AGENTLEAK_LOCAL_MODE="1", AGENTLEAK_PUBLIC_MODE="0")
        os.environ.pop("AGENTLEAK_LLM_BASE_URL", None)
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(300):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            exercise(f"http://127.0.0.1:{sock.getsockname()[1]}", args)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()
