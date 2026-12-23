"""Pure validation and sampling for InterfaceIntent presentation timelines."""

import math
import re


_SCHEMA = "org.ozma.temporal/1"
_PROPERTIES = {"x", "y", "opacity", "scale", "rotation"}
_TARGET = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    if abs(value) > 1.7976931348623157e308 or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def validate_timeline(spec, targets=None):
    """Validate a timeline and return a detached canonical JSON-compatible copy."""
    if not isinstance(spec, dict) or set(spec) != {
        "schema",
        "durationMs",
        "easing",
        "tracks",
    }:
        raise ValueError(
            "timeline must have exactly schema, durationMs, easing, and tracks"
        )
    if spec["schema"] != _SCHEMA:
        raise ValueError("unsupported timeline schema")
    duration = spec["durationMs"]
    if (
        isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 1 <= duration <= 60000
    ):
        raise ValueError("durationMs must be an integer from 1 to 60000")
    if spec["easing"] not in ("linear", "smoothstep"):
        raise ValueError("unsupported easing")
    tracks = spec["tracks"]
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= 256:
        raise ValueError("tracks must contain 1 to 256 entries")
    allowed = None if targets is None else set(targets)
    seen = set()
    canonical_tracks = []
    bounds = {
        "x": (-1e6, 1e6),
        "y": (-1e6, 1e6),
        "rotation": (-36000, 36000),
        "opacity": (0, 1),
        "scale": (0.01, 100),
    }
    for track in tracks:
        if not isinstance(track, dict) or set(track) != {
            "target",
            "property",
            "from",
            "to",
        }:
            raise ValueError(
                "each track must have exactly target, property, from, and to"
            )
        target, prop = track["target"], track["property"]
        if not isinstance(target, str) or not _TARGET.fullmatch(target):
            raise ValueError("invalid target id")
        if type(prop) != str or prop not in _PROPERTIES:
            raise ValueError("unsupported property")
        if allowed is not None and target not in allowed:
            raise ValueError("target is not allowed")
        key = (target, prop)
        if key in seen:
            raise ValueError("duplicate target/property track")
        seen.add(key)
        lo, hi = bounds[prop]
        start, end = _number(track["from"], "from"), _number(track["to"], "to")
        if not lo <= start <= hi or not lo <= end <= hi:
            raise ValueError(f"{prop} values out of range")
        canonical_tracks.append(
            {"target": target, "property": prop, "from": start, "to": end}
        )
    return {
        "schema": _SCHEMA,
        "durationMs": duration,
        "easing": spec["easing"],
        "tracks": canonical_tracks,
    }


class Timeline:
    """Sample validated tracks at an elapsed time without external effects."""

    def __init__(self, spec, targets=None):
        self.spec = validate_timeline(spec, targets)
        self._last = None

    def sample(self, elapsed_ms, *, reduced_motion=False):
        elapsed = _number(elapsed_ms, "elapsed_ms")
        duration = self.spec["durationMs"]
        progress = 1.0 if reduced_motion else min(1.0, max(0.0, elapsed / duration))
        if self.spec["easing"] == "smoothstep":
            progress = progress * progress * (3.0 - 2.0 * progress)
        result = {}
        for track in self.spec["tracks"]:
            value = (
                track["to"]
                if progress == 1
                else track["from"] + (track["to"] - track["from"]) * progress
            )
            result.setdefault(track["target"], {})[track["property"]] = value
        return result

    def changes(self, elapsed_ms, *, reduced_motion=False):
        current = self.sample(elapsed_ms, reduced_motion=reduced_motion)
        changed = {
            key: dict(values)
            for key, values in current.items()
            if self._last is None or self._last.get(key) != values
        }
        self._last = current
        return changed
