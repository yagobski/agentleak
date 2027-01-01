# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Text files are decoded with the locale's encoding unless told otherwise.

``open()`` and the :mod:`pathlib` text helpers fall back to
``locale.getpreferredencoding(False)``: UTF-8 on most CI machines, cp1252 on
a Western desktop, GBK on a Chinese one. A report, pack or fixture holding a
single non-ASCII character — an em dash, a Chinese scenario name — then fails
to decode on every machine whose locale is narrower than the file, and the
suite fails there with ``UnicodeDecodeError`` while passing everywhere else.
PEP 597 will not change the default for existing code, so the encoding has to
be named at the call site.

This guard walks the shipped code, the scripts and the tests, and fails on
any text-mode file I/O that leaves the encoding to the locale. Binary mode
(``"rb"``, ``"wb"``, ...) is fine without it, as are the file-descriptor
helpers ``os.open`` and friends, which take flags rather than a mode string.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCANNED = ("src", "scripts", "tests")


def _mode_is_text(node: ast.Call, mode_index: int) -> bool:
    mode: ast.expr | None = None
    if len(node.args) > mode_index:
        mode = node.args[mode_index]
    for keyword in node.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    if mode is None:
        return True  # open(file) and fdopen(fd) default to text
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return "b" not in mode.value
    return True  # a computed mode could be text; do not let it slip by


def _offenders(path: Path) -> list[str]:
    """Lines of ``path`` whose text-mode file I/O leaves the encoding to the locale."""
    offenders: list[str] = []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        attribute = func.attr if isinstance(func, ast.Attribute) else ""
        bare = func.id if isinstance(func, ast.Name) else ""
        named_encoding = any(kw.arg == "encoding" for kw in node.keywords)
        bad = False
        if attribute == "read_text" or bare == "read_text":
            # Path.read_text(encoding=None, errors=None): a positional value
            # is the encoding, so only a call with no arguments at all is bare.
            bad = not named_encoding and len(node.args) < 1
        elif attribute == "write_text" or bare == "write_text":
            # Path.write_text(data, encoding=None, errors=None)
            bad = not named_encoding and len(node.args) < 2
        elif bare in {"open", "fdopen", "TextIOWrapper"} or attribute in {"fdopen", "TextIOWrapper"}:
            # Builtins open(file, mode, ...) and fdopen(fd, mode, ...). Only the
            # bare names count: os.open, tarfile.open, Path.open and the urllib
            # opener's .open are not text-file helpers, and are not policed here
            # (the text-mode Path.open calls are checked by eye; they are few).
            if bare == "TextIOWrapper" or attribute == "TextIOWrapper":
                bad = not named_encoding
            else:
                bad = not named_encoding and _mode_is_text(node, 1)
        if bad:
            offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    return offenders


def test_every_text_file_io_names_its_encoding() -> None:
    offenders: list[str] = []
    for directory in SCANNED:
        for path in sorted((ROOT / directory).rglob("*.py")):
            if ".venv" in path.parts or "node_modules" in path.parts:
                continue
            offenders.extend(_offenders(path))
    assert not offenders, (
        "text-mode file I/O without an explicit encoding — the locale default "
        "is not UTF-8 everywhere (GBK, cp1252, ...):\n" + "\n".join(offenders)
    )
