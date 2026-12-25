import pytest
from ozma_sdk.scene import Sequence, validate_scene
from ozma_sdk.widget_intent import compile_tree, validate_records
from test_scene_delta import scene


def frame(**values):
    return dict(delayMs=20, durationMs=100, easing="linear", to={"box": values})


def test_delay_seek_retarget_and_revision():
    frames = [frame(x=100, y=20), frame(x=200)]
    player = Sequence(scene(), frames)
    assert player.sample(70) == {"box": dict(x=50, y=10)}
    assert player.sample(125) == {"box": dict(x=100, y=20)}
    assert player.sample(0, reduced_motion=True) == {"box": dict(x=200, y=20)}
    next_player = player.retarget(70, [frame(x=0)])
    assert (
        next_player.sample(0)["box"]["x"] == 50
        and next_player.scene["nodes"][0]["y"] == 10
    )
    records = compile_tree(
        "scene",
        [
            dict(
                id="root",
                role="window",
                parent=None,
                label="Scene",
                visible=True,
                enabled=True,
            )
        ],
        scene=scene(),
        keyframes=frames,
    )
    assert validate_records(records) == records
    records["intent"]["extensions"]["org.ozma.scene/1"]["segments"][0][0] = 0
    with pytest.raises(ValueError):
        validate_records(records)


def test_invalid_scene_and_tracks():
    s = scene()
    s["nodes"][0]["parent"] = "box"
    with pytest.raises(ValueError):
        validate_scene(s)
    with pytest.raises(ValueError):
        Sequence(scene(), [frame(opacity=2)])
    with pytest.raises(ValueError):
        Sequence(scene(), [frame(x=3)] * 129)
