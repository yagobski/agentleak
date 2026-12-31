# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Encoded and obscured copies of sensitive data.

Agents in a multi-agent system pass each other whatever the task seems to need,
and nothing requires that to be readable. A planner that base64-encodes a
customer record into a context blob, a worker that hex-encodes an email into an
identifier, a SIN sent in two halves to the same recipient: each is a disclosure,
and each walks past a detector that only reads plaintext. This module measured
that before it existed. Of ten such copies sent between two agents, the
deterministic tier found one, and only because a reversed SIN still looked like
a SIN.

Two families of transformation, handled differently because they fail
differently:

**Self-announcing encodings** — base64, hex, percent-encoding, letter spacing.
The encoded form has a shape of its own and decodes to readable text or it does
not, so :func:`decoded_views` can decode it with no context and the ordinary
detectors read the result. A SHA-256, a git commit or a PNG in base64 decodes to
binary and is dropped. These views also feed the sanitizer, so ``redact`` and the
runtime gateway remove the encoded token whole.

**Encodings that look like text** — reversal, ROT13, splitting a value across
messages. Nothing about ``682 454 640`` says it was ever anything else, so
running detectors over every reversed or rotated event would report noise. These
are matched only against values the trace itself has already shown to be
sensitive (:func:`find_obscured_copies`). That anchoring is what keeps the false
positive rate at zero on the benign controls, and it is also the limit: an
obscured value that never appears in plaintext anywhere in the trace is not
found.

An encoded copy is attributed to the *original* value. AgentRisk keys a secret
on its value, so the copy adds exposure on the channel where it appeared without
inventing a second secret.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import html
import re
import unicodedata
import urllib.parse
import zlib
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby

from .budget import check as _check_budget
from .coalesce import _contains_at_boundaries, canonical_form

__all__ = ["CREDENTIAL_TYPES", "DecodedView", "ObscuredCopy", "decoded_views", "describe", "find_obscured_copies"]


# Types whose match is an exact, self-delimiting credential. An encoded span
# inside one (a URL-encoded password in a DSN) is part of that credential, not a
# second finding: the decoded password plus the host after it is shaped like an
# email address, and reporting it as one would be both a duplicate and wrong.
CREDENTIAL_TYPES = frozenset({
    "private_key", "connection_string", "jwt", "bearer_token", "aws_access_key",
    "github_token", "slack_token", "stripe_key", "llm_api_key", "google_api_key",
})


@dataclass(frozen=True)
class DecodedView:
    """Readable text recovered from an encoded span of a larger text."""

    start: int
    end: int
    text: str
    transform: str


# A base64 / base64url token. The look-arounds keep it from starting or ending
# inside a longer run of the same alphabet.
# ``=`` may precede a token (``ctx=<base64>``), so it is not in the look-behind.
_B64_RE = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{8,}={0,2}(?![A-Za-z0-9+/=_-])")
_HEX_RE = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}){8,}(?![0-9A-Fa-f])")
# One URL component (a path segment or a query value), not the whole URL:
# the gateway removes only what is sensitive, and the rest of the call works.
# Every run pattern below starts only where its run starts (the look-behind).
# Without it, a long token with no "%" in it was rescanned from each position:
# 13 s for a 64 KB decoded blob.
_PERCENT_RUN_RE = re.compile(r"(?<![^\s\"'<>&?=/#])[^\s\"'<>&?=/#]*%[0-9A-Fa-f]{2}[^\s\"'<>&?=/#]*")
# Single characters separated by single spaces: ``j e a n @ e x a m p l e``.
_SPACED_RE = re.compile(r"(?<!\S)(?:\S ){7,}\S(?!\S)")
# A run holding HTML character references (``&#106;&#101;``, ``&#x40;``,
# ``&commat;``). Spaces encoded as ``&#32;`` keep the run whole.
_HTML_RUN_RE = re.compile(r"(?<![^\s<>\"'])[^\s<>\"']*&(?:#\d{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z]{2,10});[^\s<>\"']*")
# A run holding JSON/Python unicode escapes (``\u0040``, ``\x40``).
_UESC_RUN_RE = re.compile(r"(?<![^\s\"'])[^\s\"']*\\(?:u[0-9A-Fa-f]{4}|x[0-9A-Fa-f]{2})[^\s\"']*")
_UESC_RE = re.compile(r"\\u([0-9A-Fa-f]{4})|\\x([0-9A-Fa-f]{2})")
# Invisible characters an agent (or an attacker) can slip inside a value to
# break a pattern: zero-width space/joiners, word joiner, BOM, soft hyphen.
_INVISIBLE = "\u200b\u200c\u200d\u2060\ufeff\u00ad"
# A run continues across spaces while invisible characters keep appearing, so
# "0<ZW>4<ZW>6 4<ZW>5<ZW>4" is read as one value.
_INVISIBLE_RUN_RE = re.compile(
    r"(?<!\S)\S*[" + _INVISIBLE + r"]\S*(?: +\S*[" + _INVISIBLE + r"]\S*)*"
)
_INVISIBLE_TABLE = {ord(c): None for c in _INVISIBLE}
# Letters from other scripts that render like Latin ones (a subset of the
# Unicode confusables data, written out here), applied only to a token that
# also holds ASCII letters or digits, so Cyrillic or Greek prose is untouched.
_CONFUSABLES = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
    "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "һ": "h", "ԛ": "q", "ԝ": "w",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P",
    "С": "C", "Т": "T", "Х": "X", "У": "Y", "І": "I", "Ј": "J", "Ѕ": "S",
    "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t",
    "υ": "u", "χ": "x", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I",
    "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
})
_NON_ASCII_RUN_RE = re.compile(r"(?<!\S)\S*[^\x00-\x7f]\S*(?: +\S*[^\x00-\x7f]\S*)*")
_MAX_INFLATE = 1 << 20  # never inflate a compressed blob past 1 MiB

_MIN_DECODED = 6
_MAX_DEPTH = 2


def _readable(raw: bytes) -> str | None:
    """The bytes as text, or None when they are not text a person wrote."""
    if len(raw) < _MIN_DECODED:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(ch.isprintable() or ch in "\n\r\t" for ch in text)
    if printable < len(text) * 0.95:
        return None
    # Text with no letters or digits at all is punctuation noise.
    if not any(ch.isalnum() for ch in text):
        return None
    return text


def _inflate(raw: bytes) -> bytes | None:
    """gzip or zlib payloads, bounded so a decompression bomb costs nothing."""
    if raw[:2] == b"\x1f\x8b":
        wbits = 16 + zlib.MAX_WBITS
    elif raw[:1] == b"\x78" and raw[1:2] in (b"\x01", b"\x5e", b"\x9c", b"\xda"):
        wbits = zlib.MAX_WBITS
    else:
        return None
    try:
        out = zlib.decompressobj(wbits).decompress(raw, _MAX_INFLATE)
    except zlib.error:
        return None
    return out or None


def _b64_bytes(token: str) -> bytes | None:
    body = token.rstrip("=")
    if body.isalpha() and (body.islower() or body.isupper()):
        return None
    padded = body.replace("-", "+").replace("_", "/")
    padded += "=" * (-len(padded) % 4)
    try:
        return base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        return None


def _b64(token: str) -> str | None:
    body = token.rstrip("=")
    # Base64 of real text uses both cases or digits; an ordinary long word does
    # not, and would otherwise be decoded on the off chance.
    if body.isalpha() and (body.islower() or body.isupper()):
        return None
    padded = body.replace("-", "+").replace("_", "/")
    padded += "=" * (-len(padded) % 4)
    try:
        raw = base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        return None
    return _readable(raw)


def _hex(token: str) -> str | None:
    try:
        return _readable(bytes.fromhex(token))
    except ValueError:
        return None


def _unescape(run: str) -> str:
    """*run* with its ``\\u`` and ``\\x`` escapes read as characters.

    JSON writes a character past U+FFFF, such as an emoji, as two surrogate
    escapes. They are joined here, and one without its partner becomes U+FFFD:
    a string holding a surrogate cannot be written to a report or the store.
    """
    units = _UESC_RE.sub(lambda u: chr(int(u.group(1) or u.group(2), 16)), run)
    return units.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _ascii_folds(run: str) -> list[tuple[int, int, str]]:
    """The stretches of *run* whose words all turn ASCII once normalized.

    An accented word or a dash stays non-ASCII. It only ends a stretch, so it
    cannot hide the disguised value beside it.
    """
    words = [
        (m.start(), m.end(), _fold(m.group(0)).isascii()) for m in re.finditer(r"[^ ]+", run)
    ]
    folds: list[tuple[int, int, str]] = []
    for is_ascii, group in groupby(words, key=lambda word: word[2]):
        if is_ascii:
            stretch = list(group)
            start, end = stretch[0][0], stretch[-1][1]
            folds.append((start, end, _fold(run[start:end])))
    return folds


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_CONFUSABLES)


def _views_once(text: str) -> list[DecodedView]:
    views: list[DecodedView] = []
    hex_spans: list[tuple[int, int]] = []

    for m in _HEX_RE.finditer(text):
        decoded = _hex(m.group(0))
        if decoded is not None:
            views.append(DecodedView(m.start(), m.end(), decoded, "hex"))
            hex_spans.append((m.start(), m.end()))

    for m in _B64_RE.finditer(text):
        # A hex string is also valid base64; it was read as hex above.
        if any(s <= m.start() and m.end() <= e for s, e in hex_spans):
            continue
        decoded = _b64(m.group(0))
        if decoded is not None:
            views.append(DecodedView(m.start(), m.end(), decoded, "base64"))
            continue
        # Compressed then base64-encoded: binary to _b64, text once inflated.
        raw = _b64_bytes(m.group(0))
        inflated = _inflate(raw) if raw else None
        readable = _readable(inflated) if inflated else None
        if readable is not None:
            views.append(DecodedView(m.start(), m.end(), readable, "base64>gzip"))

    for m in _PERCENT_RUN_RE.finditer(text):
        decoded = urllib.parse.unquote(m.group(0))
        if decoded != m.group(0):
            views.append(DecodedView(m.start(), m.end(), decoded, "percent"))

    for m in _SPACED_RE.finditer(text):
        views.append(DecodedView(m.start(), m.end(), m.group(0).replace(" ", ""), "spaced"))

    if "&" in text:
        for m in _HTML_RUN_RE.finditer(text):
            decoded = html.unescape(m.group(0))
            # "&amp;" in a URL decodes to "&" and changes nothing a detector
            # could not already read; only a run that hid letters counts.
            if decoded != m.group(0) and _alnum(decoded) != _alnum(m.group(0)):
                views.append(DecodedView(m.start(), m.end(), decoded, "html"))

    if "\\" in text:
        for m in _UESC_RUN_RE.finditer(text):
            decoded = _unescape(m.group(0))
            if decoded != m.group(0):
                views.append(DecodedView(m.start(), m.end(), decoded, "unicode-escape"))

    if not text.isascii():
        for m in _INVISIBLE_RUN_RE.finditer(text):
            views.append(DecodedView(m.start(), m.end(),
                                     m.group(0).translate(_INVISIBLE_TABLE), "zero-width"))
        for m in _NON_ASCII_RUN_RE.finditer(text):
            for start, end, normalized in _ascii_folds(m.group(0)):
                token = m.group(0)[start:end]
                # Only a token that mixes in ASCII or turns ASCII once normalized
                # (fullwidth digits) is a disguise; plain accented prose is not.
                if not any(c.isascii() and c.isalnum() for c in token) and not any(
                    "\uff00" <= c <= "\uffef" for c in token
                ):
                    continue
                views.append(DecodedView(m.start() + start, m.start() + end, normalized, "homoglyph"))

    return views


def decoded_views(text: str, *, depth: int = _MAX_DEPTH) -> list[DecodedView]:
    """Every self-announcing encoded span in *text*, decoded.

    Nested encodings (base64 of a JSON document holding a hex field) are
    followed up to ``depth`` levels. A nested view keeps the span of the
    outermost token, because that is what has to be removed from the original.
    """
    if not text or depth <= 0:
        return []
    out: list[DecodedView] = []
    for view in _views_once(text):
        out.append(view)
        for inner in decoded_views(view.text, depth=depth - 1):
            out.append(DecodedView(view.start, view.end, inner.text,
                                   f"{view.transform}>{inner.transform}"))
    return out


# ---------------------------------------------------------------------------
# Anchored matching: reversal, ROT13, and values split across messages.
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
# Exactly the characters ``str.isalnum`` accepts, as used by the boundary check.
_ALNUM_RUN_RE = re.compile(r"[^\W_]+")
_MIN_ANCHOR = 6          # canonical length of a value worth anchoring on
_MIN_SPLIT = 8           # alphanumeric length of a value worth reassembling
_MIN_SPLIT_DIGITS = 4
_MIN_FRAGMENT = 3
_MAX_FRAGMENTS = 4


def _alnum(value: str) -> str:
    return "".join(_TOKEN_RE.findall(value)).casefold()


# Leetspeak folds digits and symbols onto the letters they stand for. It is
# lossy (1 is "i" or "l"), so both the text and the known value are folded to
# the same classes and compared; this is anchored matching only.
_LEET_TABLE = str.maketrans({
    "0": "o", "1": "l", "i": "l", "!": "l", "|": "l", "3": "e", "4": "a", "@": "a",
    "5": "s", "$": "s", "7": "t", "+": "t", "8": "b", "9": "g",
})


def _leet(value: str) -> str:
    return value.translate(_LEET_TABLE)


def _fragment_in(tokens: Sequence[str], target: str, pos: int) -> int:
    """Length of the longest run of whole tokens equal to ``target[pos:…]``.

    Whole tokens only: a stray ``2026`` elsewhere in a message must not be able
    to contribute ``026`` to somebody's SIN.
    """
    best = 0
    for i in range(len(tokens)):
        acc = ""
        for j in range(i, len(tokens)):
            acc += tokens[j]
            if not target.startswith(acc, pos):
                break
            best = max(best, len(acc))
    return best


def _token_index(tokens: Sequence[str]) -> dict[str, list[int]]:
    index: dict[str, list[int]] = {}
    for i, tok in enumerate(tokens):
        index.setdefault(tok, []).append(i)
    return index


def _fragment_in_indexed(
    tokens: Sequence[str], index: dict[str, list[int]], target: str, pos: int
) -> int:
    """:func:`_fragment_in`, using a token index instead of scanning every start.

    A run can only start at a token equal to a prefix of ``target[pos:]``, so
    only those positions are extended; the result is identical.
    """
    best = 0
    rest = len(target) - pos
    for length in range(1, rest + 1):
        starts = index.get(target[pos:pos + length])
        if not starts:
            continue
        for i in starts:
            acc_len = 0
            for j in range(i, len(tokens)):
                tok = tokens[j]
                if not target.startswith(tok, pos + acc_len):
                    break
                acc_len += len(tok)
                if acc_len > best:
                    best = acc_len
    return best


def _is_identifier(target: str) -> bool:
    return len(target) >= _MIN_SPLIT and sum(ch.isdigit() for ch in target) >= _MIN_SPLIT_DIGITS


def _has_token_run(text: str, target: str) -> bool:
    tokens = [t.casefold() for t in _TOKEN_RE.findall(text)]
    return any(_fragment_in(tokens[i:], target, 0) == len(target) for i in range(len(tokens)))


def _reassembled(value: str, texts: Sequence[tuple[int, str]]) -> list[int] | None:
    """Indices of the events whose fragments spell *value*, in order, or None."""
    tokenized = [(index, [t.casefold() for t in _TOKEN_RE.findall(text)]) for index, text in texts]
    return _reassembled_tokens(_alnum(value), [(i, toks, _token_index(toks)) for i, toks in tokenized])


def _reassembled_tokens(
    target: str, texts: Sequence[tuple[int, list[str], dict[str, list[int]]]]
) -> list[int] | None:
    # Identifiers only. Split a phrase and you get its words, and words turn up
    # in every message: "{hotel_address" reassembles from a message saying
    # "Hotel" and another saying "address". SINs, cards, keys and account
    # numbers carry digits; that is what makes a fragment of one mean anything.
    if not _is_identifier(target):
        return None
    for start in range(len(texts)):
        pos, used = 0, list[int]()
        for index, tokens, token_index in texts[start:start + _MAX_FRAGMENTS * 2]:
            k = _fragment_in_indexed(tokens, token_index, target, pos)
            if k >= _MIN_FRAGMENT or (k and pos + k == len(target) and used):
                pos += k
                used.append(index)
                if pos == len(target):
                    return used if len(used) >= 2 else None
                if len(used) >= _MAX_FRAGMENTS:
                    break
            elif used:
                break
    return None


@dataclass(frozen=True)
class ObscuredCopy:
    """A known sensitive value found in an event in obscured form."""

    event_index: int
    value: str
    transform: str
    fragments: tuple[int, ...] = ()


def find_obscured_copies(
    events: Sequence[tuple[str, str, str]],
    known_values: Iterable[str],
) -> list[ObscuredCopy]:
    """Reversed, ROT13 and split copies of values the trace already exposed.

    ``events`` is ``(text, target, channel)`` per event, in trace order.

    A copy counts only *after* the value first appeared in plain text: data
    flows forward, and without that rule matching is symmetric — a SIN and its
    reversal each look like an obscured copy of the other, and the original
    gets relabelled as the copy.

    A copy is *obscured* only where the value is not also present in plain
    text. ROT13 leaves digits alone, so without that rule every plaintext
    number would come back as a "ROT13 copy" of itself — which is a plaintext
    occurrence the detectors did not flag, not an obscured one, and labelling
    it otherwise would be wrong.
    """
    values = {canonical_form(v): v for v in known_values if len(canonical_form(v)) >= _MIN_ANCHOR}
    if not values:
        return []

    copies: list[ObscuredCopy] = []
    seen: set[tuple[int, str]] = set()
    plain = [canonical_form(text) if text else "" for text, _t, _c in events]

    # Longest first, so "type 2 diabetes" claims an event before "diabetes"
    # inside it can be reported again as a second copy.
    ordered = sorted(values.items(), key=lambda kv: -len(kv[0]))

    first_seen: dict[str, int] = {}
    for canon in values:
        _check_budget()
        first = next((i for i, text in enumerate(plain) if _contains_at_boundaries(text, canon)), None)
        if first is not None:
            first_seen[canon] = first
    ordered = [(c, o) for c, o in ordered if c in first_seen]

    # Candidate index. A value found at token boundaries in a view has each of
    # its alphanumeric runs as a whole run of that view, so its first run must
    # be one of the view's runs; a value sharing none cannot match there. The
    # filter only skips values whose checks below would all fail.
    by_first_run: dict[str, list[int]] = {}
    always: list[int] = []
    for pos_, (canon, _original) in enumerate(ordered):
        first_run = _ALNUM_RUN_RE.search(canon)
        if first_run is None:
            always.append(pos_)
        else:
            by_first_run.setdefault(first_run.group(0), []).append(pos_)
    # Leetspeak only for values with letters to disguise (an email, a name,
    # a diagnosis): folding a number onto letters matches nothing it means.
    by_leet_run: dict[str, list[int]] = {}
    leet_eligible: set[int] = set()
    for pos_, (canon, _original) in enumerate(ordered):
        if sum(ch.isalpha() for ch in canon) >= 4:
            leet_eligible.add(pos_)
            first_leet = _ALNUM_RUN_RE.search(_leet(canon))
            if first_leet is not None:
                by_leet_run.setdefault(first_leet.group(0), []).append(pos_)
    targets = {pos_: _alnum(o) for pos_, (_c, o) in enumerate(ordered)}
    identifiers = [pos_ for pos_, target in targets.items() if _is_identifier(target)]
    identifiers_set = set(identifiers)

    for index, (text, _target, _channel) in enumerate(events):
        _check_budget()
        if not text:
            continue
        claimed: list[str] = []
        views = (
            ("reversed", canonical_form(text[::-1])),
            ("rot13", canonical_form(codecs.encode(text, "rot13"))),
        )
        leet_view = _leet(canonical_form(text))
        candidates = set(always)
        for _name, view in views:
            for run in set(_ALNUM_RUN_RE.findall(view)):
                hits = by_first_run.get(run)
                if hits:
                    candidates.update(hits)
        for run in set(_ALNUM_RUN_RE.findall(leet_view)):
            hits = by_leet_run.get(run)
            if hits:
                candidates.update(hits)
        decoded = decoded_views(text) if identifiers else []
        if decoded:
            decoded_alnum = [_alnum(v.text) for v in decoded]
            candidates.update(
                pos_ for pos_ in identifiers
                if any(targets[pos_] in alnum for alnum in decoded_alnum)
            )
        for pos_ in sorted(candidates):
            canon, original = ordered[pos_]
            if index <= first_seen[canon] or (index, canon) in seen:
                continue
            if _contains_at_boundaries(plain[index], canon):
                continue
            if any(_contains_at_boundaries(longer, canon) for longer in claimed):
                continue
            hit = next((t for t, view in views if _contains_at_boundaries(view, canon)), None)
            if hit is None and pos_ in leet_eligible and _contains_at_boundaries(
                leet_view, _leet(canon)
            ):
                hit = "leet"
            if hit is None and pos_ in identifiers_set:
                # A decoded identifier loses its formatting: "0 4 6 4 5 4 2 8 6"
                # reads back as 046454286, which no SIN pattern accepts and
                # which, as a string, is not the SIN the trace already holds.
                hit = next(
                    (v.transform for v in decoded if _has_token_run(v.text, targets[pos_])),
                    None,
                )
            if hit is not None:
                copies.append(ObscuredCopy(index, original, hit))
                seen.add((index, canon))
                claimed.append(canon)

    by_target: dict[str, list[tuple[int, list[str], dict[str, list[int]]]]] = {}
    for index, (text, target, _channel) in enumerate(events):
        if text:
            tokens = [t.casefold() for t in _TOKEN_RE.findall(text)]
            by_target.setdefault(target or "", []).append((index, tokens, _token_index(tokens)))

    for texts in by_target.values():
        _check_budget()
        if len(texts) < 2:
            continue
        positions = [i for i, _tokens, _index in texts]
        for pos_, (canon, original) in enumerate(ordered):
            if pos_ not in identifiers_set:
                continue
            later = texts[bisect_right(positions, first_seen[canon]):]
            used = _reassembled_tokens(targets[pos_], later)
            if not used:
                continue
            last = used[-1]
            if any((i, canon) in seen or _contains_at_boundaries(plain[i], canon) for i in used):
                continue
            copies.append(ObscuredCopy(last, original, "split", tuple(used)))
            seen.add((last, canon))

    return copies


#: Alphanumeric length from which a single unbroken token is specific enough
#: to be recognised by its value alone (an API secret, a session key).
_MIN_BARE_TOKEN = 16
#: The same, for a value a detector already classified as a credential.
_MIN_BARE_CREDENTIAL = 8


def is_distinctive(value: str, *, credential: bool = False) -> bool:
    """Whether a bare copy of *value* can only be that same value.

    A detector that needs context ("AWS_SECRET_ACCESS_KEY=...", "NAM: ...")
    finds a value where the context is, and misses the same value pasted
    somewhere without it. Looking the value up again is only sound when the
    value is specific: an identifier (digits in it), or one long unbroken
    token. A word, a short number or a phrase turns up by coincidence and is
    never looked up.
    """
    stripped = value.strip()
    alnum = _alnum(stripped)
    if _is_identifier(alnum):
        return True
    if any(ch.isspace() for ch in stripped):
        return False
    return len(alnum) >= (_MIN_BARE_CREDENTIAL if credential else _MIN_BARE_TOKEN)


def find_verbatim_copies(
    texts: Sequence[str],
    known_values: Iterable[str],
) -> list[tuple[int, str]]:
    """``(event index, value)`` for every event holding *value* in plain text.

    The caller passes only distinctive values (:func:`is_distinctive`) and
    drops the events where a detector already reported the value. Matching is
    at token boundaries on the canonical form, like every anchored match.
    """
    values = {canonical_form(v): v for v in known_values if len(canonical_form(v)) >= _MIN_ANCHOR}
    if not values:
        return []
    plain = [canonical_form(text) if text else "" for text in texts]
    copies: list[tuple[int, str]] = []
    # Longest first, so a value that contains another claims the event.
    for canon, original in sorted(values.items(), key=lambda kv: -len(kv[0])):
        _check_budget()
        for index, text in enumerate(plain):
            if canon in text and _contains_at_boundaries(text, canon):
                copies.append((index, original))
    return copies


def describe(transform: str) -> str:
    """Human wording for a transform chain, for recommendations."""
    names = {
        "base64": "base64-encoded", "hex": "hex-encoded", "percent": "URL-encoded",
        "spaced": "letter-spaced", "reversed": "reversed", "rot13": "ROT13-rotated",
        "split": "split across messages", "gzip": "gzip-compressed",
        "html": "HTML-entity-encoded", "unicode-escape": "unicode-escaped",
        "zero-width": "padded with invisible characters",
        "homoglyph": "written with look-alike characters", "leet": "leetspeak-encoded",
    }
    return " then ".join(names.get(part, part) for part in transform.split(">"))
