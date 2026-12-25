"""Browser presentation resources for admitted, application-independent widget intent."""

from importlib.resources import files
from copy import deepcopy
from .program_intent import plan, PROFILE

from .widget_intent import validate_records
from .widget_models import validate_model


def projection(records, state):
    """Use the native planner as the browser host's context evaluator."""
    admitted = validate_records(records)
    if PROFILE not in admitted["intent"]["extensions"]:
        raise ValueError("compiled commands required")
    return dict(
        revision=admitted["application"]["revision"], groups=plan(admitted, state=state)
    )


def presentation(records, *, rules=None, models=None):
    """Return detached records and trusted static assets; the host supplies authority."""
    admitted = validate_records(records)
    plan(admitted, rules=rules)
    if models is None:
        models = {}
    if not isinstance(models, dict):
        raise ValueError("model map required")
    roles = {
        n["id"]: n["role"]
        for n in admitted["intent"]["content"]
        if n["visibility"] == ["visible"]
    }
    checked = {}
    for key, model in models.items():
        value = validate_model(model)
        if {"table": "table", "tree": "tree", "text-area": "document"}.get(
            roles.get(key)
        ) != value["type"]:
            raise ValueError("model role mismatch")
        checked[key] = value
    assets = files("ozma_sdk").joinpath("delivery_assets")
    return {
        "records": admitted,
        "rules": deepcopy(
            admitted["intent"]["extensions"].get(PROFILE, {}).get("rules", rules or {})
        ),
        "models": checked,
        "script": "\n".join(
            assets.joinpath(name).read_text(encoding="utf8")
            for name in (
                "temporal.js",
                "scene.js",
                "scene_sequence.js",
                "command_bar.js",
                "program_models.js",
            )
        ),
        "style": assets.joinpath("suite.css").read_text(encoding="utf8"),
    }
