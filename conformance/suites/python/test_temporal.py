import math
import unittest
import pytest

from ozma_sdk.temporal import Timeline, validate_timeline


def spec():
    return {
        "schema": "org.ozma.temporal/1",
        "durationMs": 1000,
        "easing": "linear",
        "tracks": [
            {"target": "box.1", "property": "x", "from": 0, "to": 10},
            {"target": "box.1", "property": "opacity", "from": 1, "to": 0},
        ],
    }


class TemporalTests(unittest.TestCase):
    def test_validation_returns_detached_canonical_copy(self):
        original = spec()
        result = validate_timeline(original, {"box.1"})
        self.assertEqual(result, original)
        result["tracks"][0]["from"] = 5
        self.assertEqual(original["tracks"][0]["from"], 0)

    def test_sampling_clamps_and_reduced_motion_finishes(self):
        timeline = Timeline(spec())
        self.assertEqual(timeline.sample(-20)["box.1"]["x"], 0)
        self.assertEqual(timeline.sample(500)["box.1"]["x"], 5)
        self.assertEqual(
            timeline.sample(5000, reduced_motion=True)["box.1"], {"x": 10, "opacity": 0}
        )

    def test_changes_returns_only_differences(self):
        timeline = Timeline(spec())
        self.assertEqual(set(timeline.changes(100)), {"box.1"})
        self.assertEqual(timeline.changes(100), {})
        self.assertEqual(set(timeline.changes(200)), {"box.1"})

    def test_rejects_invalid_values_and_shape(self):
        for value in (True, math.nan, math.inf):
            bad = spec()
            bad["tracks"][0]["to"] = value
            with self.assertRaises(ValueError):
                validate_timeline(bad)
        bad = spec()
        bad["tracks"].append(dict(bad["tracks"][0]))
        with self.assertRaises(ValueError):
            validate_timeline(bad)
        with self.assertRaises(ValueError):
            Timeline(spec(), {"other"})

    def test_smoothstep_midpoint(self):
        value = spec()
        value["easing"] = "smoothstep"
        self.assertEqual(Timeline(value).sample(500)["box.1"]["x"], 5)


if __name__ == "__main__":
    unittest.main()


def test_admitted_temporal_targets_and_revision():
    from ozma_sdk.widget_intent import compile_tree, validate_records

    nodes = [
        dict(id=k, parent=p, role=r, label=k, visible=True, enabled=True)
        for k, p, r in [("root", None, "window"), ("marker", "root", "label")]
    ]
    spec = dict(
        schema="org.ozma.temporal/1",
        durationMs=300,
        easing="linear",
        tracks=[{"target": "marker", "property": "opacity", "from": 1, "to": 0.3}],
    )
    original = compile_tree("scene", nodes)
    animated = compile_tree("scene", nodes, timeline=spec)
    assert original["application"]["tasks"] == animated["application"]["tasks"]
    assert validate_records(animated) == animated
    animated["intent"]["extensions"][spec["schema"]]["durationMs"] = 1
    with pytest.raises(ValueError):
        validate_records(animated)
    nodes[0]["visible"] = False
    with pytest.raises(ValueError):
        compile_tree("scene", nodes, timeline=spec)
