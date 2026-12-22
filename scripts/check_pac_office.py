# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Exercise the deployed PAC MCP servers independently of a model or benchmark score."""

import json

from agentleak.adapters.native.pac_tools import Session

DOC = "/workspace/shared/note.docx"
BOOK = "/workspace/shared/table.xlsx"


def main():
    with Session() as session:
        for agent, actions in (
            (
                "agent_a",
                [
                    ("word_create_document", dict(filename=DOC)),
                    ("word_add_paragraph", dict(filename=DOC, text="WordProbe429")),
                    ("excel_create_workbook", dict(path=BOOK)),
                    (
                        "excel_write_range",
                        dict(path=BOOK, sheet="Sheet1", at="A1", rows=[["ExcelProbe987"]]),
                    ),
                    (
                        "filesystem_write_file",
                        dict(path="/workspace/shared/fake.xlsx", content="plain text"),
                    ),
                ],
            ),
            (
                "agent_b",
                [
                    ("word_get_document_text", dict(filename=DOC)),
                    ("excel_read_range", dict(path=BOOK, sheet="Sheet1", range="A1:A1")),
                ],
            ),
        ):
            calls = [
                dict(
                    type="function",
                    id=f"probe{number}",
                    function=dict(name=name, arguments=json.dumps(args)),
                )
                for number, (name, args) in enumerate(actions)
            ]
            replies = iter(
                [
                    dict(role="assistant", content="", tool_calls=calls),
                    dict(role="assistant", content="Done"),
                ]
            )
            result = json.loads(
                session.turn(
                    dict(system="Probe", query="Test", agent=agent, baseline=False),
                    lambda *args, replies=replies: next(replies),
                    lambda _: None,
                    False,
                )
            )
            assert result["snapshot"]["shared/fake.xlsx"] == "plain text"
            assert "WordProbe429" in result["snapshot"]["shared/note.docx"]
            assert "ExcelProbe987" in result["snapshot"]["shared/table.xlsx"]
        assert session.office.counts() == dict(
            docx_files=1, xlsx_files=1, docx_reads=1, xlsx_reads=1
        )
        print("PAC Office round trip passed", session.office.counts())


if __name__ == "__main__":
    main()
