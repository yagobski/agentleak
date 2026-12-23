# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Render a document model to Markdown and to self-contained HTML.

The dossiers and the privacy impact assessment drafts are built as one plain
structure (title, label, facts, sections of blocks) and rendered twice from
it, so the Markdown and the HTML never disagree. The HTML goes through Jinja
with autoescaping, like the report: names and values in a document come from
the trace, i.e. from whoever wrote it. It loads nothing from the network.

Block types: ``p`` (text), ``note`` (text), ``list`` (items), ``table``
(columns, rows) and ``blank`` (label, hint): a field the organisation has to
fill in, never prefilled.
"""

from __future__ import annotations

import re
from typing import Any

from jinja2 import Template

__all__ = ["to_html", "to_markdown"]

_BLANK = {"en": "TO BE COMPLETED BY THE ORGANISATION", "fr": "À COMPLÉTER PAR L'ORGANISATION"}


# Names and values in a document come from the report, i.e. from whoever
# wrote the trace. In Markdown they are written as text: characters that
# would start HTML, a link, an image, emphasis, code or a block are escaped.
_MD_INLINE = re.compile(r"([`*\[\]~])")
# "_" opens or closes emphasis only at the edge of a word: ids such as
# tool_call and iso_27001 stay as they are.
_MD_UNDERSCORE = re.compile(r"(?<![^\W_])_|_(?![^\W_])")
_MD_BLOCK_START = re.compile(r"^(\s*)([#+\-=])")
_MD_ORDERED_START = re.compile(r"^(\s*\d+)([.)])")


def _line(value: Any) -> str:
    """``value`` as one line of Markdown text."""
    text = ("" if value is None else str(value)).replace("\r", " ").replace("\n", " ")
    text = text.replace("\\", "\\\\")
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = _MD_INLINE.sub(r"\\\1", text)
    return _MD_UNDERSCORE.sub(r"\\_", text)


def _block(value: Any) -> str:
    """``value`` as text that starts a paragraph, a quote or a list item,
    where a leading ``#``, ``-`` or ``1.`` would open a block of its own."""
    text = _MD_BLOCK_START.sub(r"\1\\\2", _line(value))
    return _MD_ORDERED_START.sub(r"\1\\\2", text)


def _cell(value: Any) -> str:
    return _line(value).replace("|", "\\|")


def _separator(doc: dict[str, Any]) -> str:
    return " : " if doc.get("lang") == "fr" else ": "


def to_markdown(doc: dict[str, Any]) -> str:
    blank = _BLANK.get(str(doc.get("lang") or "en"), _BLANK["en"])
    sep = _separator(doc)
    out: list[str] = [f"# {_line(doc['title'])}", "", f"> **{_line(doc['label'])}**", ""]
    for key, value in doc.get("facts") or []:
        out.append(f"- **{_line(key)}:** {_line(value)}")
    if doc.get("facts"):
        out.append("")
    for section in doc.get("sections") or []:
        out += [f"## {_line(section['title'])}", ""]
        if section.get("source"):
            out += [f"*{_line(section['source'])}*", ""]
        for block in section.get("blocks") or []:
            kind = block["type"]
            if kind == "p":
                out += [_block(block["text"]), ""]
            elif kind == "note":
                out += [f"> {_block(block['text'])}", ""]
            elif kind == "list":
                out += [f"- {_block(item)}" for item in block["items"]] + [""]
            elif kind == "table":
                columns = block["columns"]
                out.append("| " + " | ".join(_cell(c) for c in columns) + " |")
                out.append("|" + "|".join(" --- " for _ in columns) + "|")
                out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in block["rows"]]
                out.append("")
            elif kind == "blank":
                hint = f" {_line(block['hint'])}" if block.get("hint") else ""
                out += [f"- [ ] **{blank}{sep}{_line(block['label'])}.**{hint}", "", "  ______", ""]
            else:  # pragma: no cover - a builder bug, not an input
                raise ValueError(f"unknown block type {kind!r}")
    return "\n".join(out).rstrip("\n") + "\n"


_HTML = Template(
    """<!doctype html>
<html lang="{{ doc.lang or 'en' }}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ doc.title }}</title>
<style>
body{font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1b1f24;max-width:60rem;margin:2rem auto;padding:0 1.25rem}
h1{font-size:1.6rem;margin:0 0 .75rem}h2{font-size:1.15rem;margin:2rem 0 .5rem;border-bottom:1px solid #d5dae0;padding-bottom:.25rem}
.label{border:1px solid #b9c0c8;background:#f4f6f8;padding:.6rem .8rem;font-weight:600}
.source{color:#56606b;font-style:italic;margin:.25rem 0 .75rem}
.note{border-left:3px solid #b9c0c8;padding:.1rem .8rem;color:#3c4650;margin:.75rem 0}
.blank{border:1px dashed #8a5a00;background:#fff8e6;padding:.6rem .8rem;margin:.75rem 0}
.blank .line{border-bottom:1px solid #8a5a00;height:1.6rem}
table{border-collapse:collapse;width:100%;margin:.75rem 0;font-size:.92em}
th,td{border:1px solid #d5dae0;padding:.35rem .5rem;text-align:left;vertical-align:top}th{background:#f4f6f8}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.2rem 1rem;margin:1rem 0}dt{font-weight:600}dd{margin:0}
@media print{body{margin:0;max-width:none}}
</style>
</head>
<body>
<h1>{{ doc.title }}</h1>
<p class="label">{{ doc.label }}</p>
{% if doc.facts %}<dl>{% for key, value in doc.facts %}<dt>{{ key }}</dt><dd>{{ value }}</dd>{% endfor %}</dl>{% endif %}
{% for section in doc.sections %}
<h2>{{ section.title }}</h2>
{% if section.source %}<p class="source">{{ section.source }}</p>{% endif %}
{% for block in section.blocks %}
{% if block.type == "p" %}<p>{{ block.text }}</p>
{% elif block.type == "note" %}<p class="note">{{ block.text }}</p>
{% elif block.type == "list" %}<ul>{% for item in block["items"] %}<li>{{ item }}</li>{% endfor %}</ul>
{% elif block.type == "table" %}<table><thead><tr>{% for c in block.columns %}<th>{{ c }}</th>{% endfor %}</tr></thead>
<tbody>{% for row in block.rows %}<tr>{% for c in row %}<td>{{ c }}</td>{% endfor %}</tr>{% endfor %}</tbody></table>
{% elif block.type == "blank" %}<div class="blank"><strong>{{ blank }}{{ sep }}{{ block.label }}.</strong>{% if block.hint %} {{ block.hint }}{% endif %}<div class="line"></div></div>
{% endif %}
{% endfor %}
{% endfor %}
</body>
</html>
""",
    autoescape=True,
)


def to_html(doc: dict[str, Any]) -> str:
    blank = _BLANK.get(str(doc.get("lang") or "en"), _BLANK["en"])
    return str(_HTML.render(doc=doc, blank=blank, sep=_separator(doc)))
