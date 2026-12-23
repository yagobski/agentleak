# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""DSSE envelopes (Dead Simple Signing Envelope, protocol v1.0.2) with Ed25519.

Follows ``secure-systems-lab/dsse`` ``protocol.md`` and ``envelope.md``: the
signature is over ``PAE(payloadType, payload)``, never over the JSON envelope,
and the verifier hands back the exact bytes it verified so a caller never
parses the payload a second time from the envelope.

Signing needs the optional ``cryptography`` package
(``pip install 'agentleak[sign]'``), the same extra the gateway evidence log
uses. Ed25519 signatures are deterministic, so one key and one payload always
give the same envelope.
"""

from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path
from typing import Any

from ..core import signing

__all__ = ["PAYLOAD_TYPE", "EnvelopeError", "pae", "sign", "verify", "payload_of"]

#: Media type of an in-toto Statement inside a DSSE envelope (in-toto spec v1).
PAYLOAD_TYPE = "application/vnd.in-toto+json"


class EnvelopeError(ValueError):
    """The envelope is malformed or no signature on it verifies."""


def pae(payload_type: str, payload: bytes) -> bytes:
    """DSSE pre-authentication encoding: ``DSSEv1 LEN(type) type LEN(body) body``."""
    kind = payload_type.encode("utf-8")
    return b"DSSEv1 %d %b %d %b" % (len(kind), kind, len(payload), payload)


def _private_key(path: str | os.PathLike[str]) -> Any:
    ed25519 = signing._ed25519()  # raises with the install hint when the extra is missing
    key = signing._serialization().load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise EnvelopeError("the signing key is not an Ed25519 private key")
    return key


def sign(payload: bytes, private_key_path: str | os.PathLike[str],
         payload_type: str = PAYLOAD_TYPE) -> dict[str, Any]:
    """Wrap ``payload`` in a DSSE envelope signed with a local Ed25519 key."""
    key = _private_key(private_key_path)
    signature = key.sign(pae(payload_type, payload))
    return {
        "payload": base64.b64encode(payload).decode("ascii"),
        "payloadType": payload_type,
        "signatures": [{
            "keyid": signing.key_id(key.public_key()),
            "sig": base64.b64encode(signature).decode("ascii"),
        }],
    }


def _b64(text: Any, what: str) -> bytes:
    """Decode standard or URL-safe base64; DSSE verifiers must accept both."""
    if not isinstance(text, str):
        raise EnvelopeError(f"{what} is not a string")
    padded = text + "=" * (-len(text) % 4)
    try:
        if "-" in text or "_" in text:
            return base64.urlsafe_b64decode(padded)
        return base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise EnvelopeError(f"{what} is not base64") from exc


def payload_of(envelope: Any) -> tuple[str, bytes]:
    """The payload type and bytes of an envelope, unverified."""
    if not isinstance(envelope, dict):
        raise EnvelopeError("a DSSE envelope is a JSON object")
    payload_type = envelope.get("payloadType")
    if not isinstance(payload_type, str) or not payload_type:
        raise EnvelopeError("payloadType is missing")
    return payload_type, _b64(envelope.get("payload"), "payload")


def verify(envelope: Any, public_key: Any, payload_type: str = PAYLOAD_TYPE) -> tuple[bytes, str]:
    """Check an envelope against one public key.

    Returns the verified payload bytes and the ``keyid`` of the signature that
    verified. ``keyid`` is a hint and plays no part in the decision. Raises
    :class:`EnvelopeError` when nothing verifies or the payload type is not
    the expected one.
    """
    found_type, payload = payload_of(envelope)
    signatures = envelope.get("signatures")
    if not isinstance(signatures, list) or not signatures:
        raise EnvelopeError("the envelope carries no signature")
    message = pae(found_type, payload)
    for entry in signatures:
        if not isinstance(entry, dict):
            continue
        try:
            raw = _b64(entry.get("sig"), "sig")
        except EnvelopeError:
            continue
        try:
            public_key.verify(raw, message)
        except Exception:  # noqa: BLE001 - InvalidSignature or a wrong key type: both are "no"
            continue
        if found_type != payload_type:
            raise EnvelopeError(f"unsupported payloadType {found_type!r}")
        return payload, str(entry.get("keyid") or "")
    raise EnvelopeError("no signature on the envelope verifies with this public key")
