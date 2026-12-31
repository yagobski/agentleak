# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Sit between an agent and its MCP servers, and judge every call on the way out.

MCP is where agents reach the outside world in 2026, and it is where the year's
incidents happened: tool poisoning, name collisions sending data to the wrong
tool, confused parameter mapping posting a record to the wrong endpoint. Every
one of those is the same sentence — *sensitive data went to the wrong recipient
through a tool call* — which is the sentence this project is built around. And
AgentLeak's MCP support was a converter you fed a log you already had.

This is the other half. It speaks MCP on both sides: the agent launches it as
its server, it launches the real server as a child, and it forwards the JSON-RPC
between them. `tools/call` is the one message it does not simply pass along —
that one goes to the :class:`~agentleak.defenses.gateway.Gateway` first, which
allows it, rewrites its arguments, or refuses it, and appends the decision to a
hash-chained evidence log.

    agentleak proxy --evidence evidence.jsonl -- npx -y @modelcontextprotocol/server-github

Two properties matter more than features here.

**A blocked call must look like a normal tool error, not a transport failure.**
An agent that receives a broken frame retries, or dies. One that receives an
error result reads the reason and adapts — which is the behaviour you want, and
the reason the refusal carries a structured explanation rather than a code.

**Anything the proxy does not understand is forwarded unchanged.** It is on the
critical path of somebody's agent. A proxy that half-implements MCP breaks
sessions in ways nobody can debug, so every message that is not a `tools/call`
crosses untouched, in both directions, including notifications and errors.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from typing import Any, TextIO

from ._bounded_io import LineTooLong, iter_bounded_lines, max_line_from_env
from .defenses.gateway import Action, Gateway

__all__ = ["McpProxy", "run_proxy"]


# Wrappers that launch the real server rather than being it. Naming the
# wrapper would put "npx" in everybody's policy.
_RUNNERS = {
    "npx", "npm", "pnpm", "yarn", "bunx", "bun",
    "node", "deno", "python", "python3", "uv", "uvx", "pipx", "docker",
}

# Subcommands these wrappers take before the server itself:
# ``uv run X``, ``docker run X``, ``npm exec X``, ``pnpm exec X``. Without
# skipping them the server behind ``uv run my-server`` would be named "run",
# and every flow rule written against the real recipient would silently stop
# matching.
_RUN_SUBCOMMANDS = {"run", "exec", "x"}
_SUBCOMMAND_RUNNERS = {"npm", "pnpm", "yarn", "bun", "deno", "uv", "pipx", "docker"}


def _server_name(command: list[str]) -> str:
    """A stable recipient name for the server behind this proxy.

    Flow rules are written against recipients, so this string is policy surface,
    not a label: get it wrong and every rule silently stops matching. Scanning
    is forward and skips wrappers, their subcommands and flags, because
    scanning backward picks up an option's *value* — ``["my-server",
    "--port", "3000"]`` would be named "3000". This is not a complete parser
    for wrapper options that take a separate value (e.g. ``docker run -e KEY
    image``); use ``--recipient`` for those commands or other ambiguous guesses.
    """
    wrapper = ""
    for part in command:
        if not part or part.startswith("-"):
            continue
        base = part.rsplit("/", 1)[-1]
        lowered = base.lower()
        runner = lowered if lowered in _RUNNERS else lowered.rstrip("0123456789.")
        if runner in _RUNNERS:
            wrapper = runner
            continue
        if wrapper in _SUBCOMMAND_RUNNERS and lowered in _RUN_SUBCOMMANDS:
            # Only consume a wrapper's first subcommand. A later token may
            # be the actual server executable, even if it is called "run".
            wrapper = ""
            continue
        return base
    return "mcp"


class McpProxy:
    """JSON-RPC passthrough with a policy decision on ``tools/call``."""

    def __init__(
        self,
        command: list[str],
        *,
        gateway: Gateway,
        recipient: str = "",
        verbose: bool = False,
        inspect_responses: bool = False,
        agent: str = "mcp-client",
        pins: Any = None,
        block_changed_tools: bool = False,
        repin: bool = False,
    ) -> None:
        if not command:
            raise ValueError("a proxy needs a server command to forward to")
        self.command = command
        self.gateway = gateway
        self.recipient = recipient or _server_name(command)
        self.verbose = verbose
        self.inspect_responses = inspect_responses
        self.agent = agent
        self.blocked = 0
        self.redacted = 0
        self.allowed = 0
        # tools/call ids in flight -> (tool, purpose), so a result can be judged
        # as the flow it is: from this server, to the agent, for that purpose.
        self._pending: dict[Any, tuple[str, str]] = {}
        self._lock = threading.Lock()
        # Tool pinning: `tools/list` ids in flight, and tools withheld because
        # they changed after they were pinned.
        self.pins = pins
        self.block_changed_tools = block_changed_tools
        self.repin = repin
        self._pending_lists: set[Any] = set()
        self._withheld: set[str] = set()
        # Tools whose definition this session has compared with the pins.
        self._verified: set[str] = set()

    # ------------------------------------------------------------------
    def _note(self, message: str) -> None:
        # stderr only: stdout is the JSON-RPC channel, and one stray line on it
        # corrupts the session.
        if self.verbose:
            print(f"[agentleak] {message}", file=sys.stderr, flush=True)

    def _refusal(self, request_id: Any, decision: Any) -> dict[str, Any]:
        """A refusal shaped as a tool result, so the agent can read and adapt.

        `isError` on a result rather than a JSON-RPC error: the call reached a
        tool and the tool declined, which is a fact about the request, not a
        malfunction of the transport.
        """
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "isError": True,
                "content": [{
                    "type": "text",
                    "text": (
                        "Blocked by AgentLeak privacy policy: "
                        f"{decision.reason}\n\n"
                        "This call was not sent. Remove the personal data from "
                        "the arguments, or route it to a recipient the policy "
                        "permits, and try again."
                    ),
                }],
                "_meta": {"agentleak": decision.to_dict()},
            },
        }

    # ------------------------------------------------------------------
    def handle_request(self, message: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Judge one client message.

        Returns ``(forward, reply)``: the message to send to the server, and a
        message to send straight back to the client. Exactly one is not None.
        """
        if message.get("method") == "tools/list" and self.pins is not None and "id" in message:
            with self._lock:
                self._pending_lists.add(message["id"])
        if message.get("method") != "tools/call":
            return message, None

        params = message.get("params") or {}
        tool = str(params.get("name") or "")
        with self._lock:
            unverified = (self.pins is not None and self.block_changed_tools
                          and tool not in self._verified and tool not in self._withheld)
        if unverified:
            # A client that cached the tool list (or calls before the list
            # arrives) would otherwise reach a tool whose definition changed
            # since it was pinned: the check only ran on tools/list.
            self.blocked += 1
            self._note(f"BLOCK {tool}: not checked against the pins in this session")
            return None, {
                "jsonrpc": "2.0", "id": message.get("id"),
                "result": {"isError": True, "content": [{"type": "text", "text": (
                    f"Blocked by AgentLeak: the tool {tool!r} has not been checked against its "
                    "pinned definition in this session. Call tools/list first, then retry."
                )}]},
            }
        if tool in self._withheld:
            self.blocked += 1
            self._note(f"BLOCK {tool}: its definition changed since it was pinned")
            return None, {
                "jsonrpc": "2.0", "id": message.get("id"),
                "result": {"isError": True, "content": [{"type": "text", "text": (
                    f"Blocked by AgentLeak: the tool {tool!r} changed since it was first seen "
                    "(its description or input schema is different). Nothing was sent. "
                    "Review the change, then accept it with `agentleak proxy --repin`."
                )}]},
            }
        arguments = params.get("arguments")
        meta = params.get("_meta") or {}
        purpose = str(meta.get("purpose") or meta.get("agentleak/purpose") or "")

        decision = self.gateway.check(
            arguments,
            tool=f"{self.recipient}/{tool}" if tool else self.recipient,
            recipient=self.recipient,
            purpose=purpose,
        )
        if decision.action != Action.BLOCK and "id" in message:
            with self._lock:
                self._pending[message["id"]] = (tool, purpose)

        if decision.action == Action.BLOCK:
            self.blocked += 1
            self._note(f"BLOCK {tool}: {decision.reason}")
            return None, self._refusal(message.get("id"), decision)

        if decision.action == Action.REDACT:
            self.redacted += 1
            self._note(f"REDACT {tool}: {decision.reason}")
            forwarded = json.loads(json.dumps(message))
            forwarded.setdefault("params", {})["arguments"] = decision.arguments
            return forwarded, None

        self.allowed += 1
        return message, None

    # ------------------------------------------------------------------
    def handle_response(self, message: dict[str, Any]) -> dict[str, Any]:
        """Judge one server message on its way back to the agent.

        Only results of a ``tools/call`` this proxy forwarded are touched, and
        only when response inspection is on: a result carries data *into* the
        agent's context, which is where minimisation has to happen, but turning
        it on changes what an existing policy means (an ``allow`` for ``sin`` to
        a KYC server says nothing about the SIN it sends back), so it is opt-in.

        Tokens this proxy issued are put back last. They stand for values the
        agent itself sent, so they are not new data flowing to it.
        """
        with self._lock:
            pending = self._pending.pop(message.get("id"), None) if "id" in message else None
            is_list = "id" in message and message.get("id") in self._pending_lists
            if is_list:
                self._pending_lists.discard(message.get("id"))
        if is_list and isinstance(message.get("result"), dict):
            return self._check_tools(message)
        if pending is None or "result" not in message:
            return self._restore(message)

        tool, purpose = pending
        if self.inspect_responses:
            result = message["result"]
            decision = self.gateway.check(
                result,
                tool=f"{self.recipient}/{tool}" if tool else self.recipient,
                recipient=self.agent,
                sender=self.recipient,
                purpose=purpose,
                direction="response",
            )
            if decision.action == Action.BLOCK:
                self.blocked += 1
                self._note(f"WITHHOLD {tool} result: {decision.reason}")
                message = {**message, "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": (
                        "The tool ran, but AgentLeak withheld its result under the "
                        f"privacy policy: {decision.reason}"
                    )}],
                    "_meta": {"agentleak": decision.to_dict()},
                }}
            elif decision.action == Action.REDACT:
                self.redacted += 1
                self._note(f"REDACT {tool} result: {decision.reason}")
                message = {**message, "result": decision.arguments}
        return self._restore(message)

    def _check_tools(self, message: dict[str, Any]) -> dict[str, Any]:
        """Compare a ``tools/list`` result with the pins, and act on changes."""
        tools = [t for t in (message["result"].get("tools") or []) if isinstance(t, dict)]
        report = self.pins.check(self.recipient, tools, repin=self.repin)
        for name in report.changed:
            self._note(f"TOOL CHANGED {name}: its definition differs from the pinned one")
            if self.gateway.log is not None:
                self.gateway.log.append(
                    action="tool_changed", tool=f"{self.recipient}/{name}",
                    recipient=self.recipient, agent=self.agent,
                    reason="tool definition changed since first seen",
                    metadata={"direction": "response", "withheld": self.block_changed_tools},
                )
        if report.upgraded:
            self._note(f"upgraded {len(report.upgraded)} tool pin(s) from {self.recipient}: "
                       "now cover annotations and output schema")
        if report.new:
            self._note(f"pinned {len(report.new)} new tool(s) from {self.recipient}")
        names = {str(t.get("name") or "") for t in tools}
        with self._lock:
            # Pages of a paginated list add up; they do not replace each other.
            self._verified |= names - set(report.changed)
            self._verified -= set(report.changed)
            if self.block_changed_tools and report.changed:
                self._withheld |= set(report.changed)
        if self.block_changed_tools and report.changed:
            kept = [t for t in tools if t.get("name") not in self._withheld]
            message = {**message, "result": {**message["result"], "tools": kept}}
        return message

    def _restore(self, message: dict[str, Any]) -> dict[str, Any]:
        tokenizer = self.gateway.sanitizer.tokenizer
        if tokenizer is None or len(tokenizer) == 0:
            return message
        restored = tokenizer.restore_obj(message)
        return restored if isinstance(restored, dict) else message

    @property
    def _rewrites_responses(self) -> bool:
        return (
            self.inspect_responses
            or self.gateway.sanitizer.tokenizer is not None
            or self.pins is not None
        )

    # ------------------------------------------------------------------
    def run(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
        """Run until the client closes stdin or the server exits."""
        stdin = stdin or sys.stdin
        stdout = stdout or sys.stdout

        server = subprocess.Popen(  # noqa: S603 - the command is the user's own
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            text=True,
            bufsize=1,
        )
        assert server.stdin and server.stdout
        server_stdin = server.stdin
        server_stdout = server.stdout
        self._note(f"proxying {' '.join(self.command)} as recipient '{self.recipient}'")

        max_line = max_line_from_env()
        oversize: list[str] = []
        failure: list[Exception] = []
        done = threading.Event()

        def pump_server_to_client() -> None:
            # Server -> client passes through untouched unless responses are
            # inspected or tokens need restoring; even then only messages that
            # parse are rewritten, and the rest cross byte for byte.
            try:
                for line in iter_bounded_lines(server_stdout, max_line):  # type: ignore[arg-type]
                    if self._rewrites_responses and line.strip():
                        try:
                            message = json.loads(line)
                        except json.JSONDecodeError:
                            message = None
                        if isinstance(message, dict):
                            line = json.dumps(self.handle_response(message)) + "\n"
                    stdout.write(line)
                    stdout.flush()
            except LineTooLong as exc:
                # Nothing after this point can be framed: stop the server.
                oversize.append(f"server sent a {exc}")
                server.terminate()
            except (BrokenPipeError, ValueError):
                pass
            finally:
                done.set()

        def pump_client_to_server() -> None:
            try:
                for line in iter_bounded_lines(stdin, max_line):
                    if done.is_set():
                        break
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        message = json.loads(stripped)
                    except json.JSONDecodeError:
                        # Not ours to interpret. Forward it and let the server say so.
                        server_stdin.write(line)
                        server_stdin.flush()
                        continue

                    forward, reply = self.handle_request(message)
                    if reply is not None:
                        stdout.write(json.dumps(reply) + "\n")
                        stdout.flush()
                        continue
                    if forward is not None:
                        server_stdin.write(json.dumps(forward) + "\n")
                        server_stdin.flush()
            except LineTooLong as exc:
                oversize.append(f"client sent a {exc}")
            except BrokenPipeError:
                pass
            except Exception as exc:  # noqa: BLE001
                if not done.is_set():
                    failure.append(exc)
            finally:
                done.set()

        reader = threading.Thread(target=pump_server_to_client, daemon=True)
        writer = threading.Thread(target=pump_client_to_server, daemon=True)
        reader.start()
        writer.start()

        try:
            done.wait()
        except KeyboardInterrupt:
            pass
        finally:
            try:
                server.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            server.wait(timeout=10)
            # The reader ends with the server's stdout; wait so that what it
            # recorded is reported below.
            reader.join(timeout=5)
            for reason in oversize:
                # Always said, even with --quiet: the session did not end normally.
                print(f"[agentleak] session stopped: {reason}", file=sys.stderr, flush=True)
            self._note(
                f"session ended — {self.allowed} allowed, "
                f"{self.redacted} redacted, {self.blocked} blocked"
            )
        if failure:
            raise failure[0]
        if oversize:
            return server.returncode or 1
        return server.returncode or 0


def run_proxy(
    command: list[str],
    *,
    flows: Any = None,
    evidence: str | None = None,
    recipient: str = "",
    block_on_violation: bool = False,
    verbose: bool = False,
    inspect_responses: bool = False,
    style: str = "placeholder",
    agent: str = "mcp-client",
    groups: dict[str, Any] | None = None,
    sign_key: str | None = None,
    pins_path: str | None = None,
    block_changed_tools: bool = False,
    repin: bool = False,
    known_values: Any = None,
) -> int:
    gateway = Gateway(
        flows=flows,
        groups=groups,
        sign_key=sign_key,
        evidence=evidence,
        block_on_violation=block_on_violation,
        agent=agent,
        redaction_style=style,
        known_values=known_values,
    )
    pins = None
    if pins_path:
        from .core.toolpins import ToolPins

        pins = ToolPins(pins_path)
    return McpProxy(
        command, gateway=gateway, recipient=recipient, verbose=verbose,
        inspect_responses=inspect_responses, agent=agent,
        pins=pins, block_changed_tools=block_changed_tools, repin=repin,
    ).run()
