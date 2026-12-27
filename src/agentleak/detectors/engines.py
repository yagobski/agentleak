# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
"""Local PII adapters. Only an operator can supply a model or executable."""

from __future__ import annotations

import atexit
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..core import budget
from ..core.agentrisk import DATA_TYPE_LEVELS
from ..core.detector import Detector, RawMatch, Severity

DEFAULT = "agentleak"
_NAMES = {
    DEFAULT: "AgentLeak",
    "vkob": "Vkob (preview)",
    "openai": "OpenAI Privacy Filter",
    "nvidia": "NVIDIA GLiNER-PII",
    "presidio": "Microsoft Presidio",
    "gliner2": "Fastino GLiNER2 PII",
    "openmed": "OpenMed Privacy Filter Multilingual v2",
    "bardsai": "bards.ai EU PII v3",
    "knowledgator": "Knowledgator GLiNER PII Large",
    "cisco": "Cisco PII Scanner",
}


class EngineError(ValueError):
    """Safe to show to a client. Never include paths, input or worker output."""


@dataclass(frozen=True)
class _Engine:
    name: str
    python: str
    model: str
    language: str
    plugin: str
    threads: int
    startup_seconds: int
    inference_seconds: int


def _limit(opts: dict[str, Any], key: str, default: int, maximum: int) -> int:
    value = opts.pop(key, _setting(key.upper(), default, maximum) or default)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError
    return value


def _configured() -> dict[str, _Engine]:
    filename = os.environ.get("AGENTLEAK_ENGINES")
    if not filename:
        return {}
    try:
        config = json.loads(Path(filename).read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise ValueError
        result = {}
        for name, opts in config.items():
            if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name) or name == DEFAULT:
                raise ValueError
            if not isinstance(opts, dict):
                raise ValueError
            threads = _limit(opts, "threads", 3, 32)
            startup = _limit(opts, "startup_seconds", 180, 900)
            inference = _limit(opts, "inference_seconds", 120, 600)
            if set(opts) - {"python", "model", "language", "plugin"}:
                raise ValueError
            if not all(isinstance(v, str) and v for v in opts.values()):
                raise ValueError
            python = opts.get("python", sys.executable)
            plugin = opts.get("plugin", "")
            model = opts.get("model", "")
            if (
                not os.path.isabs(python)
                or not os.path.isfile(python)
                or not os.access(python, os.X_OK)
            ):
                continue
            if name not in _NAMES:
                if not os.path.isabs(plugin) or not os.path.isfile(plugin):
                    continue
            elif plugin:
                raise ValueError
            elif name == "presidio":
                model = model or "en_core_web_lg"
            elif not os.path.isabs(model) or not os.path.isdir(model):
                continue
            result[name] = _Engine(
                name, python, model, opts.get("language", "en"), plugin, threads, startup, inference
            )
        return result
    except (OSError, ValueError, RecursionError):
        raise EngineError(
            "Invalid AGENTLEAK_ENGINES file. Check the server configuration."
        ) from None


def catalog() -> list[dict[str, Any]]:
    try:
        configured = _configured()
    except EngineError:
        configured = {}
    return [
        {
            "id": name,
            "label": _NAMES.get(name, name),
            "configured": name == DEFAULT or name in configured,
        }
        for name in dict.fromkeys([*_NAMES, *configured])
    ]


def resolve(name: str) -> _Engine:
    spec = _configured().get(name)
    if spec is None:
        raise EngineError(
            "Unknown or unconfigured PII engine. Choose a configured engine or AgentLeak."
        )
    return _effective(spec)


def _effective(spec: _Engine) -> _Engine:
    limits = _overrides.get(spec.name)
    if not limits:
        return spec
    return replace(
        spec,
        threads=limits["threads"],
        startup_seconds=limits["startup_seconds"],
        inference_seconds=limits["inference_seconds"],
    )


# Only offsets cross back from inference. A closed vocabulary keeps arbitrary
# provider labels (including text echoed by a faulty plugin) out of reports.
_ALIASES = {
    "email": "email_address private_email emailaddress",
    "person_name": "person private_person name full_name first_name middle_name last_name firstname lastname fullname name_medical_professional",
    "phone_number": "phone private_phone phonenumber fax_number telephone",
    "address": "private_address postal_address street_address street location_address location_street",
    "ip_address": "ipv4 ipv6 ip ipaddress",
    "date_of_birth": "dob dateofbirth birth_date",
    "ssn": "us_ssn social_security_number socialsecuritynumber",
    "sin": "ca_sin",
    "national_id": "id_number national_id_number tax_id tax_number tax_identification_number passport passport_number driver_license driver_license_number drivers_license_number government_id us_passport us_driver_license us_itin passportnumber idcardnumber nationalidnumber taxid",
    "credit_card": "payment_card credit_debit_card credit_card_number card_number card_cvv cvv creditcardnumber creditcard payment_card_security",
    "account_number": "bank_account bank_account_number bankaccount accountnumber us_bank_number bank_account_identifier",
    "iban": "iban_code",
    "health_identifier": "health_id medical_record_number patient_id_number health_plan_beneficiary_number healthcare_number medicalrecordnumber",
    "health_condition": "condition disease injury",
    "medication": "drug",
    "special_category": "blood_type race_ethnicity sexuality religious_belief political_view biometric_identifier biometric_data ethnic_origin health_data political_opinion religion_or_belief sexual_orientation trade_union_membership",
    "secret_assignment": "secret password pin http_cookie access_token recovery_code auth_secret",
    "api_key": "apikey",
}
_TYPES = {alias: dtype for dtype, names in _ALIASES.items() for alias in names.split()}
_TYPES.update({name: name for name in DATA_TYPE_LEVELS})
_LEVELS = [Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL]


def _matches(name: str, text: str, spans: Any, minimum: float = 0.0) -> list[RawMatch]:
    if not isinstance(spans, list):
        raise ValueError
    candidates = []
    for span in spans:
        if not isinstance(span, list) or len(span) != 4:
            raise ValueError
        start, end, label, score = span
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(text)
            or not isinstance(label, str)
            or not label.strip()
            or type(score) not in (int, float)
            or not math.isfinite(score)
            or not 0 <= score <= 1
        ):
            raise ValueError
        if score < minimum:
            continue
        kind = _TYPES.get(re.sub(r"[ -]+", "_", label.lower()), "pii")
        candidates.append((start, -end, kind, -score))
    # Some models return full names plus first and last names, or URL
    # fragments within an email. Avoid charging for those fragments again.
    hits = []
    covered: dict[str, int] = {}
    for start, negative_end, kind, negative_score in sorted(candidates):
        end = -negative_end
        if covered.get(kind, 0) >= end or (kind == "pii" and covered.get("email", 0) >= end):
            continue
        covered[kind] = end
        hits.append(
            RawMatch(
                data_type=kind,
                severity=_LEVELS[DATA_TYPE_LEVELS.get(kind, 2) - 1],
                confidence=-negative_score,
                matched_value=text[start:end],
                detector=name,
                recommendation="Mask this value before sending it to the destination.",
            )
        )
    return hits


# Serial inference, with one separate cold start. No request data is ever
# put in a loading thread. Waiting for a model does not block a resident one.
_lock = threading.Lock()
_Process = subprocess.Popen[bytes]
_workers: OrderedDict[_Engine, tuple[float, _Process]] = OrderedDict()


@dataclass
class _Load:
    spec: _Engine
    process: _Process
    done: threading.Event = field(default_factory=threading.Event)
    failed: bool = False
    requested: bool = False
    cancelled: bool = False


_loading: _Load | None = None
_active: tuple[_Engine, _Process] | None = None
_overrides: dict[str, dict[str, int]] = {}
_paused: set[str] = set()
_failed: set[str] = set()
_generation = 0
_LIMITS = {"threads": 32, "startup_seconds": 900, "inference_seconds": 600}


class EngineBusy(EngineError):
    """An admin operation would interfere with active work."""


def _validate_limits(values: dict[str, int]) -> None:
    if set(values) != set(_LIMITS) or any(
        type(values[k]) is not int or not 1 <= values[k] <= cap for k, cap in _LIMITS.items()
    ):
        raise EngineError(
            "Expected integer threads (1–32), startup_seconds (1–900) and inference_seconds (1–600)."
        )


def restore_limits(saved: dict[str, dict[str, int]]) -> None:
    global _generation
    with _lock:
        for values in saved.values():
            _validate_limits(values)
        _overrides.clear()
        _overrides.update(saved)
        _generation += 1


def manage(
    name: str, action: str, values: dict[str, int], save: Callable[[str, dict[str, int]], None]
) -> None:
    """Only registered model IDs and bounded numbers can cross the admin API."""
    global _generation
    if action == "configure":
        _validate_limits(values)
    elif action not in ("load", "unload", "reset") or values:
        raise EngineError("Invalid engine action or parameters.")
    if not _lock.acquire(blocking=False):
        raise EngineBusy("An analysis is running. Retry when it finishes.")
    try:
        spec = resolve(name)
        pending = _loading and _loading.spec.name == name
        cached = next((k for k in _workers if k.name == name), None)
        if action == "unload":
            if pending and _loading and _loading.requested:
                raise EngineBusy("An analysis requested this model. Wait for loading to finish.")
            _paused.add(name)
            _failed.discard(name)
            if pending and _loading:
                _loading.cancelled = True
                _loading.process.kill()
            if cached:
                _stop(_workers.pop(cached)[1])
            return
        if pending:
            raise EngineBusy("Model is loading. Wait for completion or cancel the load.")
        if cached and _workers[cached][1].poll() is not None:
            _stop(_workers.pop(cached)[1])
            cached = None
        if action == "load":
            if cached is None:
                if _loading or len(_workers) >= max(1, _setting("SLOTS", 2, 8)) or _pressure():
                    raise EngineBusy(
                        "No capacity. Wait for loading to finish or unload an idle engine."
                    )
                _begin(spec, manual=True)
            _paused.discard(name)
            return
        if cached and _loading:
            raise EngineBusy("Wait for the other model to finish loading before reconfiguring.")
        save(name, values)
        if values:
            _overrides[name] = values.copy()
        else:
            _overrides.pop(name, None)
        _generation += 1
        updated = resolve(name)
        if cached and cached != updated:
            _stop(_workers.pop(cached)[1])
            if not _pressure():
                try:
                    _begin(updated, manual=True)
                except (EngineError, OSError):
                    _failed.add(name)
    finally:
        _lock.release()


def runtime() -> dict[str, Any]:
    # Inference holds _lock during blocking I/O. Take shallow snapshots so
    # polling can still see CPU and memory while a worker is busy.
    jobs = {k.name: ("ready", p) for k, (_, p) in _workers.copy().items()}
    loading, active = _loading, _active
    if loading:
        jobs[loading.spec.name] = ("loading", loading.process)
    if active:
        jobs[active[0].name] = ("busy", active[1])
    configured = _configured()
    rows = []
    for name in dict.fromkeys([*_NAMES, *configured]):
        state = "builtin" if name == DEFAULT else "unavailable"
        limits = None
        pid = None
        if name in configured:
            spec = _effective(configured[name])
            limits = {k: getattr(spec, k) for k in _LIMITS}
            state = "failed" if name in _failed else "idle"
            if name in jobs:
                phase, process = jobs[name]
                if process.poll() is None:
                    state, pid = phase, process.pid
                else:
                    state = "failed"
        rows.append(
            dict(
                id=name,
                label=_NAMES.get(name, name),
                state=state,
                pid=pid,
                cancellable=bool(loading and loading.spec.name == name and not loading.requested),
                preferred=name == _preferred(),
                paused=name in _paused,
                limits=limits,
                overridden=name in _overrides,
            )
        )
    return dict(
        engines=rows,
        slots=max(1, _setting("SLOTS", 2, 8)),
        idle_seconds=_setting("IDLE_SECONDS", 0, 86400),
        reserve_mb=_setting("RESERVE_MB", 0, 1048576),
        pressure=_pressure(),
    )


def _setting(key: str, default: int, maximum: int) -> int:
    try:
        value = int(os.getenv("AGENTLEAK_ENGINE_" + key, str(default)))
    except ValueError:
        return default
    return value if 0 <= value <= maximum else default


def _preferred() -> str:
    return os.getenv("AGENTLEAK_ENGINE_PRELOAD", "")


def _pressure() -> bool:
    # Linux host headroom. Also account for a lower container limit on
    # cgroup v2, discounting reclaimable inactive file pages.
    reserve = _setting("RESERVE_MB", 0, 1048576) * 1024**2
    if not reserve:
        return False
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:") and int(line.split()[1]) * 1024 < reserve:
                return True
        group = Path("/sys/fs/cgroup")
        limit = int((group / "memory.max").read_text(encoding="utf-8"))
        used = int((group / "memory.current").read_text(encoding="utf-8"))
        stats = dict(line.split() for line in (group / "memory.stat").read_text(encoding="utf-8").splitlines())
        return limit - used + int(stats.get("inactive_file", "0")) < reserve
    except (OSError, ValueError, IndexError):
        return False


def _evict() -> None:
    key = next((k for k in _workers if k.name != _preferred()), next(iter(_workers)))
    _stop(_workers.pop(key)[1])


def _sweep() -> None:
    ttl = _setting("IDLE_SECONDS", 0, 86400)
    now = time.monotonic()
    for spec, (last, proc) in list(_workers.items()):
        if proc.poll() is not None or (ttl and spec.name != _preferred() and now - last >= ttl):
            _stop(_workers.pop(spec)[1])
    if _workers and _pressure():
        _evict()


def _stop(process: subprocess.Popen[bytes]) -> None:
    process.kill()
    process.wait()
    if process.stdin:
        # Closing flushes what is still buffered, and the process is gone.
        with suppress(OSError):
            process.stdin.close()
    if process.stdout:
        process.stdout.close()


@atexit.register
def _shutdown() -> None:
    global _loading
    with _lock:
        if _loading:
            _loading.process.kill()
            _loading = None
        while _workers:
            _evict()
        _paused.clear()
        _failed.clear()
        _overrides.clear()


def _start(spec: _Engine) -> subprocess.Popen[bytes]:
    # Do not forward API keys or database credentials to model code.
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "HOME",
            "SYSTEMROOT",
            "TMPDIR",
            "TEMP",
            "HF_HOME",
            "TIKTOKEN_CACHE_DIR",
        )
        if k in os.environ
    }
    env.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        TOKENIZERS_PARALLELISM="false",
        OMP_NUM_THREADS=str(spec.threads),
        MKL_NUM_THREADS=str(spec.threads),
        OPENBLAS_NUM_THREADS=str(spec.threads),
    )
    return subprocess.Popen(
        [
            spec.python,
            "-I",
            "-u",
            str(Path(__file__).with_name("_worker.py")),
            spec.name,
            spec.model,
            spec.language,
            spec.plugin,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        bufsize=-1,
    )


def _timeout(seconds: int) -> float:
    current = budget.current_budget()
    if current and current.deadline:
        return max(0.001, min(float(seconds), current.deadline - time.monotonic()))
    return float(seconds)


def _load_worker(job: _Load) -> None:
    global _loading
    proc = job.process
    timer = threading.Timer(job.spec.startup_seconds, proc.kill)
    try:
        timer.start()
        assert proc.stdin and proc.stdout
        # An empty string loads weights without sending data to the detector.
        proc.stdin.write(b'""\n')
        proc.stdin.flush()
        job.failed = proc.stdout.readline(4) not in (b"[]\n", b"[]\r\n")
    except (OSError, ValueError, RuntimeError):
        job.failed = True
    finally:
        timer.cancel()
        with _lock:
            job.failed = job.failed or job.cancelled
            if _loading is job and job.failed and job.spec.name not in _paused:
                _failed.add(job.spec.name)
            if job.failed or _loading is not job:
                _stop(proc)
            else:
                _workers[job.spec] = (time.monotonic(), proc)
            if _loading is job:
                _loading = None
            job.done.set()


def _begin(spec: _Engine, *, manual: bool = False) -> _Load:
    global _loading
    limit = max(1, _setting("SLOTS", 2, 8))
    while not manual and _workers and (len(_workers) >= limit or _pressure()):
        _evict()
    if _pressure():
        raise EngineError("Not enough memory for another PII model. Retry later.")
    job = _Load(spec, _start(spec))
    _failed.discard(spec.name)
    _loading = job
    try:
        threading.Thread(target=_load_worker, args=(job,), daemon=True).start()
    except RuntimeError:
        _loading = None
        _stop(job.process)
        raise EngineError("PII engine busy. Retry the analysis.") from None
    return job


def prefetch_enabled() -> bool:
    return bool(_setting("PREFETCH", 0, 1))


def prefetch(config: Any) -> None:
    """Best effort after a project save. Never wait or evict for speculation."""
    settings = config.get("detection") if isinstance(config, dict) else None
    if not isinstance(settings, dict) or not prefetch_enabled():
        return
    if settings.get("prefetch") is False:
        return
    name = settings.get("engine")
    if not isinstance(name, str) or name == DEFAULT or not _lock.acquire(blocking=False):
        return
    try:
        if name not in _paused and not _loading and len(_workers) < max(1, _setting("SLOTS", 2, 8)):
            spec = resolve(name)
            if spec not in _workers and not _pressure():
                _begin(spec)
    except (OSError, EngineError):
        pass  # A real analysis still validates the engine and reports failures.
    finally:
        _lock.release()


def _maintain(stop: threading.Event) -> None:
    # Never displace a demanded engine just to prewarm a model.
    retry = 0.0
    while not stop.is_set():
        with _lock:
            if stop.is_set():
                return
            _sweep()
            if (
                _preferred()
                and _preferred() not in _paused
                and not _loading
                and time.monotonic() >= retry
                and not _pressure()
            ):
                try:
                    spec = resolve(_preferred())
                    if spec not in _workers and len(_workers) < max(1, _setting("SLOTS", 2, 8)):
                        retry = time.monotonic() + 300
                        _begin(spec)
                except (OSError, EngineError):
                    retry = time.monotonic() + 300
        stop.wait(15)


def maintain() -> threading.Event | None:
    if not (
        _preferred()
        or _setting("IDLE_SECONDS", 0, 86400)
        or _setting("RESERVE_MB", 0, 1048576)
        or _setting("PREFETCH", 0, 1)
    ):
        return None
    stop = threading.Event()
    threading.Thread(target=_maintain, args=(stop,), daemon=True).start()
    return stop


class LocalEngine(Detector):
    """PII slot in the regular pipeline, including decoded views and scans."""

    def __init__(self, name: str, minimum: float = 0.0) -> None:
        self.minimum = minimum
        self._generation = _generation
        self.spec = resolve(name)
        self.name = name
        self.tier = f"pii:{name}"

    def detect(self, text: str) -> list[RawMatch]:
        global _active
        if not text.strip():
            return []
        budget.check()
        while True:
            if not _lock.acquire(timeout=_timeout(self.spec.inference_seconds)):
                budget.check()
                raise EngineError("PII engine busy. Retry the analysis.")
            try:
                budget.check()
                if self._generation != _generation:
                    self.spec = resolve(self.name)
                    self._generation = _generation
                _paused.discard(self.name)
                cached = _workers.pop(self.spec, None)
                if cached:
                    if cached[1].poll() is None:
                        _active = self.spec, cached[1]
                        try:
                            return self._infer(cached[1], text)
                        finally:
                            _active = None
                    _stop(cached[1])
                job = _loading or _begin(self.spec)
                if job.spec == self.spec:
                    job.requested = True
            except OSError:
                raise EngineError("PII engine could not start. Check its local runtime.") from None
            finally:
                _lock.release()
            ready = job.done.wait(_timeout(job.spec.startup_seconds + 1))
            budget.check()
            if not ready:
                raise EngineError("PII engine is still loading. Retry the analysis.")
            if job.failed and job.spec == self.spec:
                raise EngineError("PII engine could not load. Check its local runtime and model.")

    def _infer(self, process: _Process, text: str) -> list[RawMatch]:
        try:
            timer = threading.Timer(_timeout(self.spec.inference_seconds), process.kill)
            try:
                timer.start()
                assert process.stdin and process.stdout
                process.stdin.write(json.dumps(text).encode() + b"\n")
                process.stdin.flush()
                response = process.stdout.readline(8 * 1024 * 1024)
                if not response.endswith(b"\n"):
                    raise ValueError
                hits = _matches(self.name, text, json.loads(response), self.minimum)
                _workers[self.spec] = (time.monotonic(), process)
                return hits
            except BaseException:
                _failed.add(self.name)
                _stop(process)
                raise
            finally:
                timer.cancel()
        except (OSError, ValueError, OverflowError, RecursionError):
            budget.check()
            raise EngineError(
                f"PII engine '{self.name}' failed. Check its local runtime and model. No score produced."
            ) from None
