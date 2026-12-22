"""Semantic validator for the read-only world-view draft envelope."""

import json
import math

SCHEMA = "org.ozma.world-view/1"
CAPABILITIES = frozenset(("camera/v1", "environment/v1"))


class WorldViewError(ValueError):
    """Invalid world-view envelope or unsupported required capability."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise WorldViewError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _exact(value, fields, name):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise WorldViewError(f"{name} fields do not match v1")


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def validate_json(raw, supported_capabilities):
    try:
        value = json.loads(raw, object_pairs_hook=_unique_object,
                           parse_constant=lambda token: (_ for _ in ()).throw(
                               WorldViewError(f"invalid JSON number: {token}")))
    except (json.JSONDecodeError, TypeError) as exc:
        raise WorldViewError("invalid JSON") from exc
    return validate(value, supported_capabilities)


def validate(value, supported_capabilities):
    _exact(value, ("schema", "revision", "required", "camera", "environment"), "envelope")
    if value["schema"] != SCHEMA or type(value["revision"]) is not int or value["revision"] != 1:
        raise WorldViewError("unsupported schema or revision")
    required = value["required"]
    if (not isinstance(required, list) or len(required) != 2
            or not all(isinstance(item, str) for item in required) or set(required) != CAPABILITIES):
        raise WorldViewError("required capability set does not match v1")
    supported = set(supported_capabilities)
    if not CAPABILITIES.issubset(supported):
        raise WorldViewError("required capability unavailable")
    camera = value["camera"]
    _exact(camera, ("zoom", "panX", "panY", "yaw", "pitch"), "camera")
    bounds = (("zoom", 1, 100), ("panX", -100, 100), ("panY", -100, 100),
              ("yaw", -2 * math.pi, 2 * math.pi), ("pitch", -1.56, 1.56))
    if any(not _number(camera[k], low, high) for k, low, high in bounds):
        raise WorldViewError("invalid camera values")
    environment = value["environment"]
    _exact(environment, ("background", "light", "haze"), "environment")
    background = environment["background"]
    if (not isinstance(background, str) or len(background) != 7 or background[0] != "#"
            or any(ch not in "0123456789abcdefABCDEF" for ch in background[1:])
            or not _number(environment["light"], 0.2, 2)
            or not _number(environment["haze"], 0, 1)):
        raise WorldViewError("invalid environment values")
    return value
