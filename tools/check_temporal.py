#!/usr/bin/env python3
"""Microbenchmark the Python temporal evaluator (not a hardware benchmark).

Run from the SDK checkout with ``python tools/check_temporal.py``. The script
reports local wall/CPU timings and encoded JSON sizes; these are measurements
of this evaluator and workload only, not general hardware-performance claims.
"""

import json
import statistics
import time

from ozma_sdk.temporal import Timeline


DURATION_MS = 1000
OBJECTS = 1000
MOVING = 16
RATES = (60, 120, 240)
REPEATS = 7
BOUNDS_WIDTH = 10
BOUNDS_HEIGHT = 10


def percentile(values, fraction):
    ordered = sorted(values)
    index = round((len(ordered) - 1) * fraction)
    return ordered[index]


def elapsed_samples(rate):
    # Include the initial and terminal instant, while preserving an exact
    # 1000 ms endpoint for each one-second run.
    return [i * DURATION_MS / rate for i in range(rate + 1)]


def make_spec():
    tracks = []
    for i in range(MOVING):
        tracks.extend(
            (
                {"target": f"item{i}", "property": "x", "from": 0, "to": 100},
                {"target": f"item{i}", "property": "y", "from": 0, "to": 50},
            )
        )
    return {
        "schema": "org.ozma.temporal/1",
        "durationMs": DURATION_MS,
        "easing": "linear",
        "tracks": tracks,
    }


def measure(rate, spec):
    times = elapsed_samples(rate)
    timeline = Timeline(spec)

    # Equality check: repeated sampling at a common time must be identical,
    # independent of the sampling cadence used to reach that time.
    common = [timeline.sample(t) for t in elapsed_samples(60)]

    # Timeline JSON is the encoded animation representation. The comparison
    # snapshots record every evaluated property at every requested time.
    snapshot = [timeline.sample(t) for t in times]
    equality = snapshot[:: rate // 60] == common
    assert equality and len(snapshot) == rate + 1
    timeline_bytes = len(json.dumps(spec, separators=(",", ":")).encode("utf-8"))
    snapshots_bytes = len(json.dumps(snapshot, separators=(",", ":")).encode("utf-8"))

    wall_ms, cpu_ms = [], []
    changed_target_counts = []
    frame_us = []
    for _ in range(REPEATS):
        start_wall, start_cpu = time.perf_counter_ns(), time.process_time_ns()
        for t in times:
            timeline.sample(t)
        wall_ms.append((time.perf_counter_ns() - start_wall) / 1e6)
        cpu_ms.append((time.process_time_ns() - start_cpu) / 1e6)

        changes = Timeline(spec)
        scene = {f"item{i}": {} for i in range(OBJECTS)}
        original = scene.copy()
        updates = 0
        for t in times:
            start = time.perf_counter_ns()
            delta = changes.changes(t)
            frame_us.append((time.perf_counter_ns() - start) / 1000)
            updates += len(delta)
            scene.update(delta)
        reused = sum(scene[k] is v for k, v in original.items())
        assert (
            reused == OBJECTS - MOVING
            and updates == len(times) * MOVING
            and changes.changes(times[-1]) == {}
        )
        changed_target_counts.append(updates)

    # Scene reuse model: all 1000 objects exist, but only the 16 animated
    # objects invalidate their own 10x10 bounds. This is a geometric workload
    # estimate, not renderer instrumentation.
    full_scene_area = OBJECTS * BOUNDS_WIDTH * BOUNDS_HEIGHT
    invalidated_area = MOVING * BOUNDS_WIDTH * BOUNDS_HEIGHT
    return {
        "rate_hz": rate,
        "sample_count": len(times),
        "common_time_equal": equality,
        "unchanged_objects_reused": reused,
        "changes_us_per_sample": {
            "p50": percentile(frame_us, 0.50),
            "p95": percentile(frame_us, 0.95),
        },
        "moving_objects": MOVING,
        "invalidated_bounds_area": invalidated_area,
        "full_scene_bounds_area": full_scene_area,
        "invalidated_area_fraction": invalidated_area / full_scene_area,
        "changed_target_updates_across_run": statistics.median(changed_target_counts),
        "wall_ms": {
            "median": statistics.median(wall_ms),
            "p50": percentile(wall_ms, 0.50),
            "p95": percentile(wall_ms, 0.95),
        },
        "cpu_ms": {
            "median": statistics.median(cpu_ms),
            "p50": percentile(cpu_ms, 0.50),
            "p95": percentile(cpu_ms, 0.95),
        },
        "encoded_bytes": {
            "timeline_once": timeline_bytes,
            "all_sampled_property_snapshots": snapshots_bytes,
        },
    }


def main():
    spec = make_spec()
    print(
        json.dumps(
            {
                "benchmark": "ozma_sdk.temporal.Timeline",
                "workload": {
                    "duration_ms": DURATION_MS,
                    "scene_objects": OBJECTS,
                    "moving_objects": MOVING,
                    "repeats": REPEATS,
                },
                "results": [measure(rate, spec) for rate in RATES],
                "note": "Local evaluator/workload measurements only; no unsupported hardware claims.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
