"""Validator for org.ozma.cooked-view/1 manifests."""

import json
import re

SCHEMA = "org.ozma.cooked-view/1"
CAPABILITIES = frozenset(("flat-mesh/v1", "perspective/v1"))


class CookedViewError(ValueError):
    """Invalid cooked-view manifest or unsupported host capability."""


def _exact(value, fields, name):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise CookedViewError(f"{name} fields do not match v1")


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def validate(value, supported_capabilities):
    _exact(value, ("schema", "revision", "required", "source", "mesh", "camera"), "envelope")
    if value["schema"] != SCHEMA or type(value["revision"]) is not int or value["revision"] != 1:
        raise CookedViewError("unsupported schema or revision")
    required = value["required"]
    if (not isinstance(required, list) or len(required) != 2
            or not all(isinstance(item, str) for item in required) or set(required) != CAPABILITIES):
        raise CookedViewError("required capability set does not match v1")
    if not CAPABILITIES.issubset(set(supported_capabilities)):
        raise CookedViewError("required capability unavailable")
    if not isinstance(value["source"], str) or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", value["source"]) is None:
        raise CookedViewError("invalid source label")
    mesh = value["mesh"]
    _exact(mesh, ("sha256", "triangles"), "mesh")
    if (not isinstance(mesh["sha256"], str) or re.fullmatch(r"[0-9a-f]{64}", mesh["sha256"]) is None
            or type(mesh["triangles"]) is not int or not 1 <= mesh["triangles"] <= 262144):
        raise CookedViewError("invalid mesh values")
    camera = value["camera"]
    _exact(camera, ("position", "yaw", "pitch", "fov_y_deg", "width", "height"), "camera")
    position = camera["position"]
    if (not isinstance(position, list) or len(position) != 3
            or not all(_number(item, -100000, 100000) for item in position)
            or not _number(camera["yaw"], -6.284, 6.284)
            or not _number(camera["pitch"], -1.56, 1.56)
            or not _number(camera["fov_y_deg"], 12, 170)
            or type(camera["width"]) is not int or not 1 <= camera["width"] <= 8192
            or type(camera["height"]) is not int or not 1 <= camera["height"] <= 8192):
        raise CookedViewError("invalid camera values")
    return value


def validate_json(raw, supported_capabilities):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise CookedViewError('duplicate JSON key')
        return obj
    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda token: (_ for _ in ()).throw(
            CookedViewError(f"invalid JSON number: {token}")))
    except (json.JSONDecodeError, TypeError) as exc:
        raise CookedViewError("invalid JSON") from exc
    return validate(value, supported_capabilities)
