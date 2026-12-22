"""Semantic validator for org.ozma.authored-world/1."""
import json
import math

SCHEMA = "org.ozma.authored-world/1"
REQUIRED = ("landmarks/v1", "materials/v1", "scenes/v1")


class AuthoredWorldError(ValueError):
    """Invalid authored-world envelope or nested record."""


def _exact(value, fields, label):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise AuthoredWorldError(f"{label} fields do not match v1")


def _names(items, maximum, label):
    if not isinstance(items, list) or len(items) > maximum:
        raise AuthoredWorldError(f"invalid {label} list")
    names = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip() or len(item["name"]) > 80:
            raise AuthoredWorldError(f"invalid {label} name")
        names.append(item["name"])
    if len(set(names)) != len(names):
        raise AuthoredWorldError(f"duplicate {label} name")


def validate(value, supported_capabilities):
    _exact(value, ("schema", "revision", "required", "landmarks", "materials", "scenes"), "envelope")
    if value["schema"] != SCHEMA or type(value["revision"]) is not int or value["revision"] != 1 or value["required"] != list(REQUIRED):
        raise AuthoredWorldError("unsupported schema, revision, or required set")
    if not set(REQUIRED).issubset(set(supported_capabilities)):
        raise AuthoredWorldError("required capability unavailable")
    _names(value["landmarks"], 64, "landmark")
    for item in value["landmarks"]:
        _exact(item, ("name", "region", "id", "binding", "x", "y", "z"), "landmark")
        if not isinstance(item["region"], str) or len(item["region"]) > 80 or any(not isinstance(item[k], str) or not item[k] or len(item[k]) > 4096 for k in ("id", "binding")) or any(type(item[k]) not in (int, float) or not math.isfinite(item[k]) or abs(item[k]) > 1 for k in ("x", "y", "z")):
            raise AuthoredWorldError("invalid landmark")
    materials = value["materials"]
    if not isinstance(materials, list) or len(materials) > 16:
        raise AuthoredWorldError("invalid materials list")
    for item in materials:
        _exact(item, ("metric", "threshold", "color", "scale"), "material")
        if item["metric"] not in ("running", "queued", "attempts") or type(item["threshold"]) is not int or not 1 <= item["threshold"] <= 1_000_000 or not isinstance(item["color"], str) or len(item["color"]) != 7 or item["color"][0] != "#" or any(c not in "0123456789abcdefABCDEF" for c in item["color"][1:]) or type(item["scale"]) not in (int, float) or not math.isfinite(item["scale"]) or not .5 <= item["scale"] <= 2:
            raise AuthoredWorldError("invalid material")
    _names(value["scenes"], 12, "scene")
    for item in value["scenes"]:
        _exact(item, ("name", "view", "layout", "comparison", "depth"), "scene")
        layouts = ("orbit", "layers", "matrix", "spatial", "dependencies")
        if not isinstance(item["depth"], bool) or item["layout"] not in layouts or (item["comparison"] is not None and item["comparison"] not in layouts):
            raise AuthoredWorldError("invalid scene")
        from .world_view import validate as validate_world_view
        validate_world_view(item["view"], ("camera/v1", "environment/v1"))
    return value


def validate_json(raw, supported_capabilities):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise AuthoredWorldError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda token: (_ for _ in ()).throw(AuthoredWorldError(f"invalid JSON number: {token}")))
    except (json.JSONDecodeError, TypeError) as exc:
        raise AuthoredWorldError("invalid JSON") from exc
    return validate(value, supported_capabilities)
