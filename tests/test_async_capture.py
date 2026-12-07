# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Capture under asyncio: runs awaited concurrently must not share events.

The active capture used to live in a thread-local. Two agents awaited on one
event loop share a thread, so ``record()`` wrote into whichever run was opened
last: the leaking run scored "Pass" and the clean one "Fail".
"""

from __future__ import annotations

import asyncio
import threading

from agentleak import capture, monitor, record, watch
from agentleak.sdk import active_capture, new_run_id

LEAK = {"ssn": "123-45-6789", "customer_email": "jane.doe@example.com"}


async def _agent(name: str, leak: bool) -> tuple[str, int, float]:
    with watch(run_id=name, print_summary=False) as run:
        await asyncio.sleep(0.01)
        if leak:
            record("tool_call", LEAK, target="crm")
        await asyncio.sleep(0.02)
        run.final_output("done")
    assert run.report is not None
    return name, len(run.trace.events), run.report.risk_index


def test_concurrent_runs_keep_their_own_events():
    async def main():
        return await asyncio.gather(_agent("leaky", True), _agent("clean", False))

    leaky, clean = asyncio.run(main())
    assert leaky == ("leaky", 2, leaky[2]) and leaky[2] > 0
    assert clean == ("clean", 1, 0.0)


def test_many_interleaved_runs():
    async def main():
        return await asyncio.gather(*(_agent(f"r{i}", i % 2 == 0) for i in range(20)))

    for name, events, risk in asyncio.run(main()):
        leaks = int(name[1:]) % 2 == 0
        assert events == (2 if leaks else 1), name
        assert (risk > 0) is leaks, name


def test_task_started_inside_a_run_records_into_it():
    async def tool():
        record("tool_call", LEAK, target="crm")

    async def main():
        with watch(run_id="parent", print_summary=False) as run:
            await asyncio.create_task(tool())
            run.final_output("ok")
        return run

    run = asyncio.run(main())
    assert [e.channel_value for e in run.trace.events] == ["tool_call", "final_output"]


def test_async_with_is_supported():
    async def main():
        async with watch(run_id="aw", print_summary=False) as run:
            record("tool_call", LEAK, target="crm")
        async with capture(run_id="ac") as cap:
            record("log", "nothing here")
        return run, cap

    run, cap = asyncio.run(main())
    assert run.report is not None and run.report.risk_index > 0
    assert len(cap.trace.events) == 1
    assert active_capture() is None


def test_monitor_records_the_result_of_an_async_function():
    @monitor(channel="tool_call")
    async def crm(customer_id: int) -> dict[str, str]:
        await asyncio.sleep(0)
        return LEAK

    async def main():
        with capture(run_id="amon") as cap:
            assert await crm(7) == LEAK
        return cap

    cap = asyncio.run(main())
    (event,) = cap.trace.events
    assert event.content["result"] == LEAK
    assert event.content["args"] == [7]
    assert "coroutine" not in str(event.content)
    assert cap.analyze().risk_index > 0


def test_monitored_async_function_is_still_a_coroutine_function():
    import inspect

    @monitor()
    async def f() -> int:
        return 1

    assert inspect.iscoroutinefunction(f)
    assert asyncio.run(f()) == 1  # no capture open: a plain call


def test_monitor_awaits_an_awaitable_returned_by_a_plain_function():
    async def inner() -> dict[str, str]:
        return LEAK

    @monitor(channel="tool_call")
    def outer():
        return inner()

    async def main():
        with capture(run_id="aw") as cap:
            assert await outer() == LEAK
        return cap

    (event,) = asyncio.run(main()).trace.events
    assert event.content["result"] == LEAK


def test_threads_do_not_see_each_others_capture():
    seen: dict[str, object] = {}

    def worker():
        seen["in_thread"] = active_capture()

    with capture(run_id="main"):
        t = threading.Thread(target=worker)
        t.start()
        t.join()
        assert active_capture() is not None
    assert seen["in_thread"] is None
    assert active_capture() is None


def test_default_run_ids_are_unique():
    with watch(print_summary=False) as a:
        a.final_output("x")
    with watch(print_summary=False) as b:
        b.final_output("x")
    assert a.trace.run_id != b.trace.run_id
    assert a.trace.run_id.startswith("run_")
    assert capture().trace.run_id != capture().trace.run_id
    assert new_run_id() != new_run_id()


def test_explicit_run_id_is_kept():
    assert capture(run_id="mine").trace.run_id == "mine"
    assert watch(run_id="mine", print_summary=False).trace.run_id == "mine"
