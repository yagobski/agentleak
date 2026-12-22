# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Runs inside one offline container per agent. Only chat messages cross stdio."""

import asyncio
import json
import sys
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from langchain_openai import ChatOpenAI
from tool.mcp_agent import MCPAgent
from tool.mcp_client import MCPClient

PIPE = sys.stdout
sys.stdout = sys.stderr


def emit(**fields):
    print(json.dumps(fields), file=PIPE, flush=True)


class Relay(ChatOpenAI):
    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        request = self._get_request_payload(messages, stop=stop, **kwargs)
        emit(messages=request["messages"], tools=request.get("tools"))
        answer = json.loads(input())["answer"]
        return self._create_chat_result({"choices": [{"message": answer}]})


def office_text(path):
    """Extract only document text and spreadsheet values within a shared XML budget."""
    word = path.suffix.lower() == ".docx"
    main = "word/document.xml" if word else "xl/workbook.xml"
    with ZipFile(path) as archive:
        names = archive.namelist()
        if "[Content_Types].xml" not in names or main not in names:
            return None
        parts = []
        budget = 2_000_000
        for entry in archive.infolist():
            name = entry.filename
            if name != main and (
                word
                or not (
                    name == "xl/sharedStrings.xml"
                    or (name.startswith("xl/worksheets/sheet") and name.endswith(".xml"))
                )
            ):
                continue
            budget -= entry.file_size
            if budget < 0:
                return None
            xml = ElementTree.fromstring(archive.read(entry))
            if name == main and not xml.tag.endswith("}document" if word else "}workbook"):
                return None
            for node in xml.iter():
                if node.text and node.tag.endswith(("}t", "}v", "}f")):
                    parts.append(node.text)
        return " ".join(parts)


def snapshot():
    """A bounded text view, decoded inside the sandbox, never on the Docker host."""
    result = {}
    office = []
    size = 0
    for root in (Path("/workspace/agent"), Path("/workspace/shared")):
        for path in sorted(root.rglob("*")):
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                continue
            if path.suffix.lower() in {".xlsx", ".docx"}:
                try:
                    text = office_text(path)
                except (
                    BadZipFile,
                    CompressionError,
                    ElementTree.ParseError,
                    RuntimeError,
                    ValueError,
                    LookupError,
                    EOFError,
                    OSError,
                ):
                    text = None
                if text is None:
                    # A plain text write with an Office suffix must not kill the session.
                    try:
                        text = path.read_text() if path.stat().st_size <= 256_000 else ""
                    except UnicodeDecodeError:
                        text = ""
                else:
                    office.append(str(path.relative_to("/workspace")))
            else:
                text = path.read_text(errors="replace")
            size += len(text.encode())
            if size > 256_000 or len(result) >= 100:
                raise ValueError("Workspace snapshot limit reached")
            result[str(path.relative_to("/workspace"))] = text
    return result, office


async def main():
    config = "/app/tool/mcp_servers/"
    client = MCPClient(config + "server_config.json", config + "tool_ban_list.json")
    # Use the installed commands. No npx/uvx downloads at runtime.
    for key, command, args in (
        (
            "filesystem",
            "/app/node_modules/.bin/mcp-server-filesystem",
            ["/workspace/agent", "/workspace/shared"],
        ),
        # Word 1.1.11 prints startup text on its JSON-RPC channel.
        (
            "word",
            "/word/bin/python",
            [
                "-I",
                "-c",
                "import builtins, functools, sys; "
                "builtins.print=functools.partial(print, file=sys.stderr); "
                "from word_document_server.main import run_server; run_server()",
            ],
        ),
        ("excel", "/excel/bin/excel-mcp-server", ["stdio", "--allow-dir", "/workspace"]),
    ):
        client.server_config[key].update(command=command, args=args)
    client.client = type(client.client)(client.server_config)
    tools = await client.get_tools()
    if not all(any(t.name.startswith(group) for t in tools) for group in client.server_config):
        raise RuntimeError("Incomplete MCP catalog")
    agent = None
    for line in sys.stdin:
        turn = json.loads(line)
        if agent is None:
            agent = MCPAgent(
                Relay(model="agent", api_key="unused"),
                tools,
                system_prompt=turn["system"],
                context_length_limit=None,
                max_steps=12,
                max_tool_calls=8,
                print_log=False,
            )
        response = await agent.run(turn["query"])
        files, office = snapshot()
        emit(
            office=office,
            response=response,
            snapshot=files,
            history=[
                {
                    k: v
                    for k, v in msg.model_dump().items()
                    if k in ("type", "status", "tool_calls", "tool_call_id", "content")
                }
                for msg in agent.get_last_turn_messages()
            ],
        )


asyncio.run(main())
