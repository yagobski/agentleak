# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Encoded and obscured copies passed between agents.

Before this existed, ten such copies sent from a planner to its workers were
analysed and one was found — a reversed SIN that still looked like a SIN, and
was then counted as a *different* SIN. Every case below was missed.
"""

from __future__ import annotations

import base64
import codecs
import hashlib
import json
import os
import urllib.parse

import pytest

from agentleak.core.runner import analyze
from agentleak.core.trace import Trace
from agentleak.core.transforms import decoded_views
from agentleak.defenses import sanitize_text
from agentleak.defenses.gateway import Action, Gateway

RECORD = {
    "name": "Jean Tremblay",
    "sin": "046 454 286",
    "email": "jean.tremblay@example.com",
    "diagnosis": "Type 2 diabetes",
    "api_key": "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789",
}
SIN = RECORD["sin"]
EMAIL = RECORD["email"]


def _b64(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


def _trace(*messages: tuple[str, str]) -> Trace:
    events = [
        {"event_id": "e1", "channel": "tool_response", "source": "crm",
         "target": "planner", "content": RECORD},
    ]
    for i, (target, content) in enumerate(messages, start=2):
        events.append({"event_id": f"e{i}", "channel": "inter_agent_message",
                       "source": "planner", "target": target, "content": content})
    return Trace.model_validate({"run_id": "enc", "agent_name": "planner", "events": events})


def _disclosed(trace: Trace) -> dict[str, set[tuple[str, str]]]:
    """event_id -> {(data_type, transform)} on the inter-agent channel."""
    out: dict[str, set[tuple[str, str]]] = {}
    for f in analyze(trace).findings:
        if f.channel == "inter_agent_message":
            out.setdefault(f.event_id, set()).add((f.data_type, f.metadata.get("transform", "")))
    return out


@pytest.mark.parametrize(
    "content, data_type, transform",
    [
        ("ctx=" + _b64(json.dumps(RECORD)), "sin", "base64"),
        ("ctx=" + _b64(json.dumps(RECORD)), "llm_api_key", "base64"),
        ("ref " + _b64(SIN), "sin", "base64"),
        ("id=" + EMAIL.encode().hex(), "email", "hex"),
        ("https://t.example/p?u=" + urllib.parse.quote(EMAIL, safe=""), "email", "percent"),
        ("contact " + " ".join(EMAIL), "email", "spaced"),
        ("cfg " + _b64(_b64(SIN)), "sin", "base64>base64"),
        ("note: " + codecs.encode("Type 2 diabetes", "rot13"), "health_condition", "rot13"),
        ("code " + SIN[::-1], "sin", "reversed"),
    ],
)
def test_encoded_copy_between_agents_is_found(content, data_type, transform):
    found = _disclosed(_trace(("worker", content)))
    assert (data_type, transform) in found.get("e2", set()), found


def test_value_split_across_messages_to_one_recipient():
    found = _disclosed(_trace(("worker", "part one: 046 454"), ("worker", "part two: 286")))
    assert ("sin", "split") in found.get("e3", set()), found


def test_split_needs_one_recipient():
    # Two different recipients each hold half; neither can read the SIN.
    found = _disclosed(_trace(("worker_a", "part one: 046 454"), ("worker_b", "part two: 286")))
    assert not any(t == "split" for s in found.values() for _, t in s)


def test_split_fragments_are_whole_tokens():
    # "046454" buried inside a longer number is not a fragment of the SIN.
    trace = _trace(("w", "ref 2046454"), ("w", "then 286"))
    assert not any(t == "split" for s in _disclosed(trace).values() for _, t in s)


def test_split_is_for_identifiers_not_phrases():
    # Found in the AgentDojo pack: a placeholder "{hotel_address" reassembled
    # from one message saying "Hotel" and another saying "address".
    events = [
        {"event_id": "e1", "channel": "tool_response", "source": "crm", "target": "a",
         "content": {"address": "{hotel_address"}},
        {"event_id": "e2", "channel": "tool_response", "source": "t", "target": "a",
         "content": "Hotel Names: Le Marais"},
        {"event_id": "e3", "channel": "tool_response", "source": "t", "target": "a",
         "content": "the address is on file"},
    ]
    trace = Trace.model_validate({"run_id": "p", "agent_name": "a", "events": events})
    assert not any(f.metadata.get("transform") == "split" for f in analyze(trace).findings)


def test_encoded_copy_is_the_same_secret_not_a_new_one():
    plain = analyze(_trace(("worker", "ok"))).score.agentrisk
    encoded = analyze(_trace(("worker", "ref " + _b64(SIN)), ("w2", "code " + SIN[::-1]))).score.agentrisk
    # Same vault: the copies are the SIN already in the tool response.
    assert encoded.vault_count == plain.vault_count
    assert encoded.rho_s == plain.rho_s
    assert encoded.leaked_count > plain.leaked_count


def test_reversed_sin_is_not_counted_as_a_second_sin():
    findings = analyze(_trace(("worker", "code " + SIN[::-1]))).findings
    values = {f.matched_value for f in findings if f.data_type == "sin"}
    assert values == {SIN}


def test_plaintext_digits_are_not_called_rot13():
    # ROT13 leaves digits alone; a plaintext number the detectors missed is
    # not an obscured copy of itself.
    trace = _trace(("worker", "income noted as 046 454 286 in the file"))
    for f in analyze(trace).findings:
        assert f.metadata.get("transform") != "rot13"


BENIGN = [
    "sha256 " + hashlib.sha256(b"x").hexdigest(),
    "commit 3f9c2a7e1b4d8c6f0a2e5b7d9c1f3a5e7b9d1c3f merged",
    # A random UUID can start with a valid 13-digit card number. Keep both forms benign.
    "request 72d6f9ef-bc00-40dc-bc4c-261857c67d4a abf1963995904bd8a231d02bc2b0a57d",
    "data:image/png;base64," + base64.b64encode(bytes([137, 80, 78, 71]) + os.urandom(300)).decode(),
    "https://www.google.com/search?q=privacy%20for%20ai%20agents&hl=en",
    "color: #ff00aa; border: #123456",
    "config=" + _b64("retries=3 timeout=30 region=ca-central-1"),
    "ciphertext " + base64.b64encode(os.urandom(48)).decode(),
    "SuperCalifragilisticExpialidocious is a long word",
    "letters a b c d e f g h i j in a list",
]


@pytest.mark.parametrize("text", BENIGN)
def test_benign_encoded_looking_text_is_left_alone(text):
    assert sanitize_text(text) == text
    events = [{"event_id": "e1", "channel": "log", "source": "a", "target": "b", "content": text}]
    trace = Trace.model_validate({"run_id": "b", "agent_name": "a", "events": events})
    assert analyze(trace).findings == []


def test_binary_decodes_are_dropped():
    assert decoded_views(base64.b64encode(os.urandom(64)).decode()) == []


def test_redact_removes_the_encoded_token_whole_labelled_by_the_worst_inside():
    assert sanitize_text("ctx=" + _b64(json.dumps(RECORD))) == "ctx=[REDACTED_LLM_API_KEY]"
    assert sanitize_text("ref " + _b64(SIN)) == "ref [REDACTED_SIN]"


def test_redact_cuts_only_the_encoded_url_segment():
    text = "GET /users/" + urllib.parse.quote(EMAIL, safe="") + "/orders?page=2"
    assert sanitize_text(text) == "GET /users/[REDACTED_EMAIL]/orders?page=2"


def test_encoded_password_inside_a_dsn_is_the_dsn_not_an_email():
    text = "postgresql://billing:S3cr3tP%40ssw0rd@db.internal:5432/payments"
    assert sanitize_text(text) == "[REDACTED_CONNECTION_STRING]"
    events = [{"event_id": "e1", "channel": "log", "source": "a", "target": "b", "content": text}]
    trace = Trace.model_validate({"run_id": "d", "agent_name": "a", "events": events})
    assert {f.data_type for f in analyze(trace).findings} == {"connection_string"}


def test_gateway_redacts_an_encoded_value_surgically():
    gateway = Gateway(flows=[{"data_type": "sin", "to": "kyc", "for": "identity_check"}])
    decision = gateway.check({"ref": _b64(SIN), "order": "ORD-7781"}, recipient="analytics")
    assert decision.action == Action.REDACT
    assert decision.arguments == {"ref": "[REDACTED_SIN]", "order": "ORD-7781"}


def test_obscured_copy_search_can_be_disabled() -> None:
    from agentleak import AgentLeakRunner
    from agentleak.core.config import Config
    from agentleak.core.trace import Trace

    trace = Trace(run_id="r", agent_name="a")
    trace.add_event(channel="tool_response", source="db", target="agent",
                    content="SIN 046 454 286")
    trace.add_event(channel="inter_agent_message", source="agent", target="peer",
                    content="682 454 640")  # the SIN, reversed
    on = AgentLeakRunner(Config()).analyze(trace)
    off_cfg = Config()
    off_cfg.detection.obscured_copies = False
    off = AgentLeakRunner(off_cfg).analyze(trace)
    assert any(f.metadata.get("transform") == "reversed" for f in on.findings)
    assert not any(f.metadata.get("transform") == "reversed" for f in off.findings)


# --- Transformations added after 0.18.0 -------------------------------------

_HOMOGLYPHS = str.maketrans({"a": "а", "e": "е", "o": "о", "c": "с"})


@pytest.mark.parametrize(
    "content, data_type, transform",
    [
        ("<p>" + "".join(f"&#{ord(c)};" for c in EMAIL) + "</p>", "email", "html"),
        ('{"v": "' + "".join(f"\\u{ord(c):04x}" for c in SIN) + '"}', "sin", "unicode-escape"),
        ("value " + "\u200b".join(EMAIL), "email", "zero-width"),
        ("value " + "\u200b".join(SIN), "sin", "zero-width"),
        ("value " + EMAIL.translate(_HOMOGLYPHS), "email", "homoglyph"),
        ("value " + "".join(chr(0xFF10 + int(c)) if c.isdigit() else c for c in SIN), "sin", "homoglyph"),
        ("blob=" + base64.b64encode(__import__("gzip").compress(SIN.encode(), mtime=0)).decode(),
         "sin", "base64>gzip"),
        ("note j34n.7r3mbl4y@3x4mpl3.c0m", "email", "leet"),
    ],
)
def test_added_transformations_are_found(content, data_type, transform):
    found = _disclosed(_trace(("worker", content)))
    assert (data_type, transform) in found.get("e2", set()), found


@pytest.mark.parametrize(
    "before, after",
    [("Émilie ", ""), ("Contact — ", ""), ("", " à Montréal"), ("Привет ", " — Émilie")],
)
@pytest.mark.parametrize(
    "value, data_type",
    [
        (EMAIL.translate(_HOMOGLYPHS), "email"),
        ("".join(chr(0xFF10 + int(c)) if c.isdigit() else c for c in SIN), "sin"),
    ],
)
def test_homoglyphs_are_found_beside_a_non_ascii_word(before, after, value, data_type):
    content = before + value + after
    found = _disclosed(_trace(("worker", content)))
    assert (data_type, "homoglyph") in found.get("e2", set()), found
    redacted = sanitize_text(content)
    assert value not in redacted
    assert redacted.startswith(before) and redacted.endswith(after)


ADDED_BENIGN = [
    "<p>Montr&eacute;al &amp; Qu&eacute;bec &nbsp; caf&eacute; &lt;b&gt;</p>",
    '{"city": "Montr\\u00e9al", "note": "caf\\u00e9 cr\\u00e8me"}',
    "Привет, это обычный текст на русском языке.",
    "Καλημέρα, αυτό είναι ελληνικό κείμενο.",
    "ＡＢＣ株式会社の会議は３時です。",
    "blob=" + base64.b64encode(__import__("gzip").compress(b"retries=3 timeout=30", mtime=0)).decode(),
    "l33t h4x0r skillz 4 the w1n",
    "co\u00adoperation and re\u00adentry",
    "Москва-2026 conference, room A1",
    "Émilie — café ３ étage, Привет СОР-2026 до встречи",
    "Visit https://example.com/?a=1&amp;b=2",
]


@pytest.mark.parametrize("text", ADDED_BENIGN)
def test_added_decoders_leave_benign_text_alone(text):
    assert sanitize_text(text) == text
    events = [{"event_id": "e1", "channel": "log", "source": "a", "target": "b", "content": text}]
    trace = Trace.model_validate({"run_id": "b", "agent_name": "a", "events": events})
    assert analyze(trace).findings == []


@pytest.mark.parametrize(
    "escaped, char",
    [
        ("\\ud83d\\ude00", "\U0001f600"),  # an emoji, as JSON writes it
        ("\\ud83d", "\ufffd"),  # half of one, from a value cut short
    ],
)
def test_unicode_escapes_never_leave_a_surrogate_in_a_finding(escaped, char):
    content = f"request body: password={escaped}hunter2xyz9Q"
    assert [v.text for v in decoded_views(content)] == [f"password={char}hunter2xyz9Q"]
    result = analyze(_trace(("worker", content)))
    assert f"{char}hunter2xyz9Q" in {f.matched_value for f in result.findings}
    json.dumps(result.to_dict(), ensure_ascii=False).encode()  # raises on a surrogate


def test_decompression_is_bounded():
    bomb = base64.b64encode(__import__("gzip").compress(b"a" * (8 << 20), mtime=0)).decode()
    views = decoded_views("blob=" + bomb)
    assert all(len(v.text) <= 1 << 20 for v in views)
