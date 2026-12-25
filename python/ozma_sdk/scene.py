"""Retained scenes and absolute-time keyframes. No application dispatch or I/O."""

import re
from copy import deepcopy
from math import isfinite

from .temporal import Timeline, validate_timeline

PROPERTIES = ("x", "y", "rotation", "scale", "opacity")


def validate_scene(scene):
    if (
        type(scene) != dict
        or set(scene) != {"schema", "width", "height", "nodes"}
        or scene["schema"] != "org.ozma.scene/1"
        or type(scene["nodes"]) != list
        or not 1 <= len(scene["nodes"]) <= 1024
    ):
        raise ValueError("invalid scene")
    depths = {None: 0}
    if any(
        type(scene[k]) != int or not 1 <= scene[k] <= 8192 for k in ("width", "height")
    ):
        raise ValueError("invalid viewport")
    for n in scene["nodes"]:
        if type(n) != dict or any(
            type(n.get(k)) != int or not 1 <= n[k] <= 8192 for k in ("width", "height")
        ):
            raise ValueError("invalid dimensions")
        if (
            set(n)
            != {"id", "parent", "kind", "text", "width", "height", "color", *PROPERTIES}
            or n["kind"] not in ("rect", "ellipse", "text")
            or type(n["text"]) != str
            or len(n["text"]) > 1024
            or type(n["color"]) != str
            or not re.fullmatch("#[a-fA-F0-9]{6}", n["color"])
        ):
            raise ValueError("invalid node")
        if (
            type(n["id"]) != str
            or n["id"] in depths
            or (n["parent"] is not None and type(n["parent"]) != str)
            or n["parent"] not in depths
            or depths[n["parent"]] >= 16
        ):
            raise ValueError("invalid scene hierarchy")
        depths[n["id"]] = depths[n["parent"]] + 1
        validate_timeline(
            dict(
                schema="org.ozma.temporal/1",
                durationMs=1,
                easing="linear",
                tracks=[
                    {"target": n["id"], "property": k, "from": n[k], "to": n[k]}
                    for k in PROPERTIES
                ],
            )
        )
    return deepcopy(scene)


class Sequence:
    """Ordered keyframes. Unspecified properties hold; parallel tracks share easing."""

    def __init__(self, scene, keyframes):
        scene = validate_scene(scene)
        self._scene = scene
        self._initial = {n["id"]: {k: n[k] for k in PROPERTIES} for n in scene["nodes"]}
        if type(keyframes) != list or not 1 <= len(keyframes) <= 128:
            raise ValueError("invalid keyframes")
        self._segments = []
        self.duration = 0
        count = 0
        state = deepcopy(self._initial)
        for frame in keyframes:
            if (
                type(frame) != dict
                or set(frame) != {"delayMs", "durationMs", "easing", "to"}
                or type(frame["delayMs"]) != int
                or not 0 <= frame["delayMs"] <= 60000
                or type(frame["to"]) != dict
                or len(frame["to"]) > 256
            ):
                raise ValueError("invalid keyframe")
            tracks = []
            for target, values in frame["to"].items():
                if (
                    target not in state
                    or type(values) != dict
                    or not values
                    or values.keys() - set(PROPERTIES)
                ):
                    raise ValueError("invalid target or property")
                for k, value in values.items():
                    tracks.append(
                        {
                            "target": target,
                            "property": k,
                            "from": state[target][k],
                            "to": value,
                        }
                    )
                    state[target][k] = value
            segment = Timeline(
                dict(
                    schema="org.ozma.temporal/1",
                    durationMs=frame["durationMs"],
                    easing=frame["easing"],
                    tracks=tracks,
                )
            )
            self.duration += frame["delayMs"]
            self._segments.append((self.duration, segment))
            self.duration += frame["durationMs"]
            count += len(tracks)
            if self.duration > 600000 or count > 4096:
                raise ValueError("sequence budget exceeded")
        self._channels = {}
        for start, segment in self._segments:
            for track in segment.spec["tracks"]:
                self._channels.setdefault(
                    (track["target"], track["property"]), []
                ).append(
                    (
                        start,
                        segment.spec["durationMs"],
                        segment.spec["easing"],
                        track["from"],
                        track["to"],
                    )
                )
        self._last = {}

    def sample(self, elapsed_ms, *, reduced_motion=False):
        if type(elapsed_ms) not in (float, int) or not isfinite(elapsed_ms):
            raise ValueError("invalid time")
        t = self.duration if reduced_motion else elapsed_ms
        result = {}
        for (target, prop), channel in self._channels.items():
            value = channel[0][3]
            for start, duration, easing, a, b in reversed(channel):
                if t < start:
                    continue
                p = min(1, (t - start) / duration)
                if easing == "smoothstep":
                    p = p * p * (3 - 2 * p)
                value = b if p == 1 else a + (b - a) * p
                break
            result.setdefault(target, {})[prop] = value
        return result

    def changes(self, elapsed_ms, *, reduced_motion=False):
        state = self.sample(elapsed_ms, reduced_motion=reduced_motion)
        changes = {k: dict(v) for k, v in state.items() if self._last.get(k) != v}
        self._last = state
        return changes

    def retarget(self, elapsed_ms, keyframes):
        """Return a new sequence whose time zero is this sampled pose."""
        pose = self.sample(elapsed_ms)
        scene = deepcopy(self._scene)
        for node in scene["nodes"]:
            node.update(pose.get(node["id"], {}))
        return Sequence(scene, keyframes)

    @property
    def scene(self):
        return deepcopy(self._scene)

    def segments(self):
        return [(start, deepcopy(segment.spec)) for start, segment in self._segments]
