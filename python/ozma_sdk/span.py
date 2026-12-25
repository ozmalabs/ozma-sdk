# SPDX-License-Identifier: MIT
"""Standalone OzmaSpan draft validator. No graph lookup, I/O or authority."""

import json
import re

SCHEMA = "org.ozma.span/1"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_IDS = ("source", "epoch", "id", "occurrence", "attempt", "edge", "actor")
_GRAPH = {"owner", "id", "revision"}
_CHOICES = {
    "direction": ("forward", "reverse"),
    "purpose": ("inspection", "search", "planning", "selection", "execution",
                "transport", "interaction", "transformation", "verification",
                "recovery", "compensation", "observation", "replay"),
    "phase": ("started", "completed", "failed"),
    "basis": ("observed", "inferred", "declared"),
    "coverage": ("complete", "partial", "unknown"),
}
_REQUIRED = {*_IDS, *_CHOICES, "schema", "graph", "time_ns", "observed_ns", "predecessors"}
_CONTEXT = {"trace_id": 32, "span_id": 16}


class SpanError(ValueError):
    """Invalid OzmaSpan observation."""


def _identifier(value):
    return isinstance(value, str) and _ID.fullmatch(value)


def validate(event):
    """Return one unchanged observation or raise SpanError."""
    if not isinstance(event, dict) or set(event) not in (_REQUIRED, _REQUIRED.union(_CONTEXT)):
        raise SpanError("invalid observation fields")
    if event["schema"] != SCHEMA:
        raise SpanError("unsupported schema")
    for name in _IDS:
        if not _identifier(event[name]):
            raise SpanError(f"invalid {name}")
    graph = event["graph"]
    if (not isinstance(graph, dict) or set(graph) != _GRAPH
            or not all(map(_identifier, graph.values()))):
        raise SpanError("invalid graph pin")
    for name, choices in _CHOICES.items():
        if event[name] not in choices:
            raise SpanError(f"invalid {name}")
    for name in ("time_ns", "observed_ns"):
        value = event[name]
        if (not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value)
                or int(value) >= 2**64):
            raise SpanError(f"invalid {name}")
    if "trace_id" in event:
        for name, size in _CONTEXT.items():
            value = event[name]
            if (not isinstance(value, str) or len(value) != size
                    or not re.fullmatch(r"[0-9a-f]+", value) or value == "0" * size):
                raise SpanError(f"invalid {name}")
    refs = event["predecessors"]
    if not isinstance(refs, list) or len(refs) > 128:
        raise SpanError("invalid predecessors")
    seen = {f"{event['source']}/{event['epoch']}/{event['id']}"}
    for ref in refs:
        if not isinstance(ref, str) or len(ref) > 386 or ref in seen:
            raise SpanError("invalid, duplicate or self predecessor")
        parts = ref.split("/")
        if len(parts) != 3 or not all(map(_identifier, parts)):
            raise SpanError("invalid predecessor key")
        seen.add(ref)
    return event


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SpanError("duplicate JSON key")
        result[key] = value
    return result


def validate_json(raw):
    """Decode JSON without silently discarding duplicate members."""
    try:
        event = json.loads(raw, object_pairs_hook=_unique)
    except (TypeError, ValueError, RecursionError) as exc:
        raise SpanError("invalid JSON") from exc
    return validate(event)
