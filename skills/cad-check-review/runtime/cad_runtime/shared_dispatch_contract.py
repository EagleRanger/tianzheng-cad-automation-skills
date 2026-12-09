"""Pure CAD handoff routing and receipt timing; never sends or controls CAD.

Callers supply authoritative participants and create ONE timeline per
(request_id, input_version, owner), then reuse it for all observations.
No title lookup, role registration, persistence, approval, or retries occur here.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import sys
import time
import uuid

_CLOCK_INSTANCE = uuid.uuid4().hex
from collections.abc import Mapping


def _thread(participants, role):
    value = participants.get(role)
    if isinstance(value, Mapping):
        value = value.get("thread_id") or value.get("target_thread_id")
    return value if isinstance(value, str) and value.strip() else None


def _first(data, names):
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return None


def _suggestion(finding):
    return finding.get("suggestion_only") is True or any(
        finding.get(key) == "suggestion_only" for key in ("kind", "type", "disposition")
    )


def _checks_by_id(checks):
    if isinstance(checks, Mapping):
        if "check_id" in checks:
            checks = [checks]
        else:
            return {str(key): (dict(value, check_id=key) if isinstance(value, Mapping)
                               else {"check_id": key, "expected_state": value})
                    for key, value in checks.items()}
    return {str(item["check_id"]): item for item in (checks or [])
            if isinstance(item, Mapping) and item.get("check_id") is not None}


def route_event(event, participants, *, findings=None, original_checks=None, scope_version=None):
    """Return a decision only. Invalid defect items are rejected individually.

    A defect carries check_id, expected_state and actual_deviation (or actual_state).
    Its expected state must equal the original check's expected_state/required_state.
    Suggestions are recorded without a target or a user-choice request.
    """
    if not isinstance(participants, Mapping):
        raise ValueError("participants must be the caller's authoritative role mapping")
    result = {"event": event, "target_thread_id": None,
              "disposition": "record_only", "reason": ""}
    routes = {
        "business_request": ("executor",),
        "execution_result": ("reviewer", "origin"),
        "execution_question": ("reviewer",),
        "review_instruction": ("executor",),
        "review_defect": ("executor",),
        "review_complete": ("project", "origin"),
        "research_terminal": ("origin", "research"),
        "needs_user_choice": ("project",),
        "scope_change": ("project",),
        "shared_interface_failure": ("shared_owner",),
    }
    # Older callers may already label an unresolved drafting question a user choice.
    # With separate roles, the reviewer first inspects the actual drawing.
    origin = _thread(participants, "origin")
    reviewer = _thread(participants, "reviewer")
    if event == "needs_user_choice" and origin and origin == _thread(participants, "executor") and reviewer and reviewer != origin:
        routes[event] = ("reviewer",)
    if event in ("ordinary_progress", "technical_success", "suggestion_only"):
        result["reason"] = "record locally; no handoff or pending answer"
        return result
    if event not in routes:
        result.update(disposition="rejected", reason="unsupported event; no route inferred")
        return result
    if event == "review_defect":
        checks = _checks_by_id(original_checks)
        accepted, rejected, suggestions = [], [], []
        for finding in findings or []:
            if not isinstance(finding, Mapping):
                rejected.append({"finding": finding, "reason": "finding must be an object"})
                continue
            if _suggestion(finding):
                suggestions.append(deepcopy(finding))
                continue
            check_id = finding.get("check_id")
            check = checks.get(str(check_id)) if check_id is not None else None
            expected = _first(finding, ("expected_state", "required_state", "original_expected_state"))
            baseline = _first(check or {}, ("expected_state", "required_state", "original_expected_state"))
            actual = _first(finding, ("actual_deviation", "deviation", "actual_state"))
            reason = None
            if not check:
                reason = "check_id is absent from original_checks"
            elif baseline is None or baseline == "" or expected is None or expected != baseline:
                reason = "expected state must match the existing original check"
            elif actual is None or actual == "" or actual == expected:
                reason = "actual deviation is missing or does not differ from expected state"
            elif scope_version is not None and any(
                item.get("scope_version") is not None and item["scope_version"] != scope_version
                for item in (finding, check)
            ):
                reason = "scope_version conflicts with the caller's current scope"
            if reason:
                rejected.append({"finding": deepcopy(finding), "reason": reason})
            else:
                accepted.append(deepcopy(finding))
        result.update(findings=accepted, rejected_findings=rejected, suggestions=suggestions)
        if not accepted:
            result.update(disposition="rejected" if rejected else "record_only",
                          reason="no original-check-backed defect to dispatch; no pending answer added")
            return result
    for role in routes[event]:
        target = _thread(participants, role)
        if target:
            result.update(target_thread_id=target, disposition="dispatch",
                          reason="direct handoff to caller-supplied " + role)
            return result
    result.update(disposition="unroutable", reason="required participant missing; no role or approval inferred")
    return result


def _utc(value=None):
    if value is None:
        parsed = datetime.now(timezone.utc)
    elif isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be an ISO-8601 timestamp with timezone") from exc
    else:
        raise ValueError("timestamp must be an ISO-8601 timestamp with timezone")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("naive timestamps are ambiguous; include Z or a UTC offset")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _identity(value, name):
    if value is None or value == "" or isinstance(value, (Mapping, list, bool)):
        raise ValueError(name + " must be a nonempty scalar identity")
    return value


def new_timeline(request_id, origin_thread_id, owner, input_version, sequence=None, issued_utc=None):
    """Create once, retain the returned dict, and observe repeatedly without reissuing.

    Wall-clock fields are UTC. Elapsed values only use monotonic clocks, never
    timestamp subtraction. caller_issued_monotonic_ns must stay with this timeline
    in the same caller PID; do not invent it when reading a legacy timeline.
    """
    return {
        "request_id": _identity(request_id, "request_id"),
        "origin_thread_id": (_identity(origin_thread_id, "origin_thread_id")
                             if origin_thread_id is not None else None),
        "owner": _identity(owner, "owner"),
        "input_version": _identity(input_version, "input_version"),
        "sequence": sequence,
        "issued_utc": _utc(issued_utc),
        "native_accepted_utc": None, "native_started_utc": None,
        "native_finished_utc": None, "native_saved_utc": None,
        "caller_observed_utc": None,
        "native_elapsed_monotonic_ms": None, "caller_elapsed_monotonic_ms": None,
        "caller_issued_monotonic_ns": time.monotonic_ns(),
        "caller_clock_pid": os.getpid(),
        "caller_clock_instance": _CLOCK_INSTANCE,
        "identity_verification": "identity_unverified_by_receipt",
        "identity_unverified_by_receipt": True,
    }


_NATIVE_TIMES = {
    "native_accepted_utc": ("native_accepted_utc", "native_accepted_at_utc", "native_accepted_at", "native_accepted"),
    "native_started_utc": ("native_started_utc", "native_started_at_utc", "native_started_at", "native_started"),
    "native_finished_utc": ("native_finished_utc", "native_finished_at_utc", "native_finished_at", "native_finished", "native_completed_utc"),
    "native_saved_utc": ("native_saved_utc", "native_saved_at_utc", "native_saved_at", "native_saved"),
}


def observe_timeline(timeline, native_receipt, observed_utc=None):
    """Merge matching actual native fields; raise ValueError on explicit mismatch.

    Identity-free old receipts remain usable and visibly unverified. Missing
    native fields remain null (or retain an earlier actual observation). Generic
    finish/save/mtime/COM-return fields are deliberately not native aliases.
    """
    if not isinstance(timeline, Mapping) or not isinstance(native_receipt, Mapping):
        raise ValueError("timeline and native_receipt must be objects")
    identity_present = []
    for key in ("request_id", "input_version", "owner"):
        _identity(timeline.get(key), "timeline." + key)
        receipt_value = _first(native_receipt, (key, "native_" + key))
        if receipt_value is not None:
            if receipt_value != timeline[key]:
                raise ValueError(key + " mismatch; stale or foreign receipt was not merged")
            identity_present.append(key)
        # If both aliases exist, neither may hide a conflicting identity.
        for alias in (key, "native_" + key):
            if native_receipt.get(alias) is not None and native_receipt[alias] != timeline[key]:
                raise ValueError(alias + " mismatch; receipt was not merged")
    result = deepcopy(dict(timeline))
    result["issued_utc"] = _utc(timeline["issued_utc"]) if timeline.get("issued_utc") is not None else None
    for field, aliases in _NATIVE_TIMES.items():
        result.setdefault(field, None)
        # Legacy receipts sometimes use bare native_saved/native_started as
        # booleans. A state flag is not a timestamp and must not create one.
        timestamp_values = {key: value for key, value in native_receipt.items()
                            if key not in ("native_accepted", "native_started", "native_finished", "native_saved")
                            or isinstance(value, (str, datetime))}
        value = _first(timestamp_values, aliases)
        if value is not None:
            result[field] = _utc(value)
    native_elapsed = _first(native_receipt, ("native_elapsed_monotonic_ms", "native_elapsed_monotonic_milliseconds"))
    result.setdefault("native_elapsed_monotonic_ms", None)
    if native_elapsed is not None:
        if isinstance(native_elapsed, bool) or not isinstance(native_elapsed, (float, int)) or not math.isfinite(native_elapsed) or native_elapsed < 0:
            raise ValueError("native monotonic elapsed must be a finite nonnegative number")
        result["native_elapsed_monotonic_ms"] = native_elapsed
    result["caller_observed_utc"] = _utc(observed_utc)
    issued_mono = timeline.get("caller_issued_monotonic_ns")
    result["caller_elapsed_monotonic_ms"] = timeline.get("caller_elapsed_monotonic_ms")
    if (timeline.get("caller_clock_pid") == os.getpid()
            and timeline.get("caller_clock_instance") == _CLOCK_INSTANCE
            and isinstance(issued_mono, int) and not isinstance(issued_mono, bool)):
        elapsed_ns = time.monotonic_ns() - issued_mono
        if elapsed_ns >= 0:
            result["caller_elapsed_monotonic_ms"] = elapsed_ns / 1_000_000
    result["identity_unverified_by_receipt"] = len(identity_present) != 3
    result["identity_verification"] = ("identity_unverified_by_receipt"
                                       if len(identity_present) != 3 else "verified")
    return result


def stable_delivery_id(request_id, input_version, target, evidence_sha256):
    """Stable identity for resending the same result to the same actual target."""
    for name, value in (("request_id", request_id), ("input_version", input_version), ("target", target)):
        _identity(value, name)
    if not isinstance(evidence_sha256, str) or len(evidence_sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in evidence_sha256):
        raise ValueError("evidence_sha256 must contain 64 hexadecimal characters")
    payload = [request_id, input_version, target, evidence_sha256.lower()]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return "cad-delivery-" + hashlib.sha256(encoded).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    # The callback contract is UTF-8 JSON, including on localized Windows.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        payload = json.loads(sys.stdin.read().lstrip("\ufeff"))
        if not isinstance(payload, dict):
            raise ValueError("stdin JSON must be an object")
        operation = payload.pop("operation")
        operations = {"route": route_event, "new_timeline": new_timeline,
                      "observe_timeline": observe_timeline, "delivery_id": stable_delivery_id}
        if operation not in operations:
            raise ValueError("unsupported operation")
        result = operations[operation](**payload)
        json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)
        sys.stdout.write("\n")
        return 0
    except (ValueError, TypeError, KeyError) as exc:
        json.dump({"error": str(exc), "disposition": "rejected", "target_thread_id": None}, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
