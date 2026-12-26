# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Standalone local inference process. Runs in the operator's Python environment."""

from __future__ import annotations

import contextlib
import json
import os
import re
import runpy
import socket
import sys
from collections.abc import Callable, Iterable
from typing import Any

Span = tuple[int, int, str, float]
Predict = Callable[[str], Iterable[Span]]

FASTINO = """
person full_name first_name middle_name last_name date_of_birth email phone_number
address street_address city state_or_region postal_code country government_id
national_id_number passport_number drivers_license_number license_number tax_id tax_number
bank_account account_number routing_number iban payment_card card_number card_expiry
card_cvv username ip_address account_id sensitive_account_id password secret api_key
access_token recovery_code sensitive_date document_date expiration_date transaction_date
""".split()

NEMOTRON = """
first_name last_name phone_number email street_address date_of_birth age gender user_name
fax_number city state postcode country county coordinate race_ethnicity language
political_view religious_belief sexuality url ssn tax_id credit_debit_card cvv pin
account_number bank_routing_number swift_bic password api_key http_cookie device_identifier
ipv4 ipv6 mac_address customer_id unique_id license_plate certificate_license_number
vehicle_identifier medical_record_number health_plan_beneficiary_number blood_type
biometric_identifier occupation company_name employee_id employment_status education_level
date_time date time
""".split()

KNOWLEDGATOR = (
    """
name|first name|last name|name medical professional|dob|age|gender|marital status|
email address|phone number|ip address|url|location address|location street|location city|
location state|location country|location zip|account number|bank account|routing number|
credit card|credit card expiration|cvv|ssn|money|condition|medical process|drug|dose|
blood type|injury|organization medical facility|healthcare number|medical code|
passport number|driver license|username|password|vehicle id|email|phone|address
""".strip()
    .replace("\n", "")
    .split("|")
)


def _gliner(path: str, nvidia: bool) -> Predict:
    from gliner import GLiNER

    model = GLiNER.from_pretrained(path, local_files_only=True).eval()
    size, labels = (384, NEMOTRON) if nvidia else (768, KNOWLEDGATOR)

    def detect(text: str) -> Iterable[Span]:
        # Overlap word windows so the model's length limit does not drop the tail.
        starts = [m.start() for m in re.finditer(r"\w+|[^\w\s]", text)]
        for i in range(0, len(starts), size - 64):
            offset = starts[i]
            end = starts[i + size] if i + size < len(starts) else len(text)
            for hit in model.predict_entities(text[offset:end], labels, threshold=0.3):
                yield offset + hit["start"], offset + hit["end"], hit["label"], float(hit["score"])
            if end == len(text):
                break

    return detect


def _load(engine: str, path: str, language: str, plugin: str) -> Predict:
    if plugin:
        return runpy.run_path(plugin)["load"](path, language)
    if engine == "vkob":
        from vkob_pii import Detector

        vkob = Detector(path)
        return lambda text: ((s.start, s.end, s.label, float(s.score)) for s in vkob.detect(text))
    if engine == "openai":
        from opf import OPF

        opf = OPF(model=path, device="cpu")

        def privacy_filter(text: str) -> Iterable[Span]:
            result = opf.redact(text)
            if result.text != text:
                raise ValueError("Changed input")
            for s in result.detected_spans:
                yield s.start, s.end, s.label, 1.0

        return privacy_filter
    if engine == "presidio":
        import spacy
        import tldextract
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import SpacyNlpEngine

        # Presidio validates email domains via the module-level extractor.
        # Use its bundled public suffix list even on a cold cache.
        tldextract.extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)
        # Check before constructing the engine: spaCy must never auto-install.
        if not spacy.util.is_package(path):
            raise ValueError("Missing spaCy package")
        nlp = SpacyNlpEngine(models=[{"lang_code": language, "model_name": path}])
        analyzer = AnalyzerEngine(nlp_engine=nlp, supported_languages=[language])
        return lambda text: (
            (s.start, s.end, s.entity_type, float(s.score))
            for s in analyzer.analyze(text=text, language=language)
        )
    if engine in ("nvidia", "knowledgator"):
        return _gliner(path, engine == "nvidia")
    if engine == "gliner2":
        from gliner2 import GLiNER2

        fastino = GLiNER2.from_pretrained(path, map_location="cpu").eval()

        def gliner2(text: str) -> Iterable[Span]:
            result = fastino.batch_extract_entities_long(
                [text], FASTINO, threshold=0.5, include_spans=True, include_confidence=True
            )[0]
            for label, hits in result["entities"].items():
                for hit in hits if isinstance(hits, list) else [hits]:
                    if hit:
                        yield hit["start"], hit["end"], label, float(hit["confidence"])

        return gliner2
    if engine == "bardsai":
        bards = runpy.run_path(os.path.join(path, "pii_detector.py"))["PIIDetector"](path)
        return lambda text: ((s["start"], s["end"], s["label"], 1.0) for s in bards.predict(text))
    if engine == "cisco":
        from transformers import AutoModel

        # Operator-reviewed modeling_pii_scanner.py in a local snapshot only.
        scanner = AutoModel.from_pretrained(
            path, local_files_only=True, trust_remote_code=True
        ).eval()
        thresholds = dict.fromkeys(scanner.config.categories, 0.5)
        return lambda text: (
            (s["start"], s["end"], s["label"], float(s["score"]))
            for s in scanner.predict(
                text,
                global_threshold={**thresholds, "EMAIL_ADDRESS": 0.8},
                token_threshold=thresholds,
            )["spans"]
        )
    if engine == "openmed":
        from openmed import extract_pii

        def medical(text: str) -> Iterable[Span]:
            result = extract_pii(text, model_name=path, lang=language, preserve_whitespace=True)
            # BIOES fragments can be separate entities even within one email.
            merged: list[Span] = []
            for s in result.entities:
                if merged and merged[-1][1:3] == (s.start, s.label):
                    start, _, _, confidence = merged.pop()
                    merged.append((start, s.end, s.label, min(confidence, float(s.confidence))))
                else:
                    merged.append((s.start, s.end, s.label, float(s.confidence)))
            return merged

        return medical
    raise ValueError("Unknown engine")


def _offline(event: str, args: tuple[Any, ...]) -> None:
    if event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"} or (
        event in {"socket.connect", "socket.sendto"}
        and args[0].family in (socket.AF_INET, socket.AF_INET6)
    ):
        raise OSError("Network disabled during detection")


def _windows(detect: Predict, text: str) -> Iterable[Span]:
    # Bound inference memory on long unbroken strings as well as prose.
    # Offsets always refer to the original Python string.
    width, overlap = 2048, 256
    for offset in range(0, len(text), width - overlap):
        chunk = text[offset : offset + width]
        if chunk.strip():
            for start, end, label, confidence in detect(chunk):
                if (
                    type(start) is not int
                    or type(end) is not int
                    or not 0 <= start < end <= len(chunk)
                ):
                    raise ValueError("Invalid model offsets")
                yield offset + start, offset + end, label, confidence
        if offset + width >= len(text):
            break


def main() -> None:
    sys.addaudithook(_offline)
    output = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        detect = _load(*sys.argv[1:])
        for line in sys.stdin.buffer:
            hits = list(_windows(detect, json.loads(line)))
            print(json.dumps(hits, allow_nan=False), file=output, flush=True)
            del line, hits


if __name__ == "__main__":
    main()
