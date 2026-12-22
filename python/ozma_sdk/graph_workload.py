"""Reference semantic validator for the experimental graph workload envelope.

This validates an observation only; it does not fetch data, authorize access,
or render a graph. Identity, visible IDs and advertised capabilities are inputs
from the caller's trusted context, never taken from the observation itself.
"""

import json
import re

MAX_SAFE_INTEGER = 9007199254740991
MAX_RECORDS = 4096
CAPABILITY = "workload-counts/v1"
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_:-]{0,63}\Z")


class GraphWorkloadError(ValueError):
    """Invalid, stale, mismatched or unsupported workload observation."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GraphWorkloadError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _integer(value):
    return type(value) is int and 0 <= value <= MAX_SAFE_INTEGER


def validate_json(raw, expected, visible_ids, supported_capabilities):
    """Parse strict JSON and validate against independent expected context.

    ``expected`` has source, apertureId, scope, generation and revision keys.
    Returns the decoded envelope; raises GraphWorkloadError on any failure.
    """
    try:
        envelope = json.loads(raw, object_pairs_hook=_unique_object,
                              parse_constant=lambda token: (_ for _ in ()).throw(
                                  GraphWorkloadError(f"invalid JSON number: {token}")))
    except (json.JSONDecodeError, TypeError) as exc:
        raise GraphWorkloadError("invalid JSON") from exc
    validate(envelope, expected, visible_ids, supported_capabilities)
    return envelope


def validate(envelope, expected, visible_ids, supported_capabilities):
    """Validate a decoded envelope; return it unchanged on success."""
    fields = {"schema", "source", "apertureId", "scope", "generation",
              "revision", "required", "records"}
    if not isinstance(envelope, dict) or set(envelope) != fields:
        raise GraphWorkloadError("envelope fields do not match v1")
    if envelope["schema"] != "ozma.graph-workload/v1":
        raise GraphWorkloadError("unsupported schema")
    for name in ("source", "apertureId", "scope"):
        if not isinstance(envelope[name], str) or not envelope[name]:
            raise GraphWorkloadError(f"invalid {name}")
    for name in ("generation", "revision"):
        if not _integer(envelope[name]):
            raise GraphWorkloadError(f"invalid {name}")
    if not isinstance(expected, dict) or not all(_integer(expected.get(k)) for k in ('generation','revision')) or any(
        envelope.get(k) != expected.get(k)
        for k in ("source", "apertureId", "scope", "generation", "revision")
    ):
        raise GraphWorkloadError("observation identity or version mismatch")
    required = envelope["required"]
    if required != [CAPABILITY]:
        raise GraphWorkloadError("required capability set is not supported by v1")
    if CAPABILITY not in set(supported_capabilities):
        raise GraphWorkloadError("required capability unavailable")
    records = envelope["records"]
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        raise GraphWorkloadError("records must be a bounded array")
    visible = set(visible_ids)
    seen = set()
    record_fields = {"id", "running", "queued", "attempts"}
    for record in records:
        if not isinstance(record, dict) or set(record) != record_fields:
            raise GraphWorkloadError("record fields do not match v1")
        ident = record["id"]
        if not isinstance(ident, str) or not _KEY.fullmatch(ident):
            raise GraphWorkloadError("invalid record id")
        if ident in seen:
            raise GraphWorkloadError("duplicate record id")
        seen.add(ident)
        if ident not in visible:
            raise GraphWorkloadError("record id is not visible in the bound graph")
        if any(not _integer(record[k]) for k in ("running", "queued", "attempts")):
            raise GraphWorkloadError("counts must be nonnegative safe integers")
        if record["running"] + record["queued"] > record["attempts"]:
            raise GraphWorkloadError("running plus queued exceeds attempts")
    return envelope
