"""Validation for constrained Ozagia program fields."""

import re
from datetime import date

_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_MAX_SPEC = 128


def _decimal(value):
    if type(value) is not str or not _DECIMAL.fullmatch(value):
        raise ValueError("invalid decimal")
    # Canonical digit tuple comparison avoids floats and Decimal context limits.
    negative = value.startswith("-")
    text = value[1:] if negative else value
    whole, dot, fraction = text.partition(".")
    fraction = fraction.rstrip("0") if dot else ""
    if not whole and not fraction:
        return False, "0", ""
    if negative and whole == "0" and not fraction:
        negative = False
    return negative, whole.lstrip("0") or "0", fraction


def _compare(a, b):
    an, aw, af = _decimal(a)
    bn, bw, bf = _decimal(b)
    if an != bn:
        return -1 if an else 1
    sign = -1 if an else 1
    if len(aw) != len(bw):
        return sign * (1 if len(aw) > len(bw) else -1)
    if aw != bw:
        return sign * (1 if aw > bw else -1)
    width = max(len(af), len(bf))
    af, bf = af.ljust(width, "0"), bf.ljust(width, "0")
    return sign * ((af > bf) - (af < bf))


def validate_field(spec):
    """Validate a field specification, returning a detached equivalent dict."""
    if (
        type(spec) is not dict
        or len(spec) > _MAX_SPEC
        or type(spec.get("type")) is not str
    ):
        raise ValueError("invalid field spec")
    kind = spec["type"]
    if kind == "decimal":
        if set(spec) != {"type", "min", "max"}:
            raise ValueError("invalid decimal spec")
        for bound in (spec["min"], spec["max"]):
            _decimal(bound)
            if len(bound) > 256:
                raise ValueError("decimal bound too long")
        if _compare(spec["min"], spec["max"]) > 0:
            raise ValueError("invalid decimal range")
    elif kind == "date":
        if set(spec) != {"type"}:
            raise ValueError("invalid date spec")
    elif kind == "enum":
        values = spec.get("values")
        if (
            set(spec) != {"type", "values"}
            or type(values) is not list
            or not 1 <= len(values) <= 256
        ):
            raise ValueError("invalid enum spec")
        if any(type(v) is not str or len(v) > 4096 for v in values) or len(
            set(values)
        ) != len(values):
            raise ValueError("invalid enum values")
    elif kind == "reference":
        if (
            set(spec) != {"type", "column"}
            or type(spec["column"]) is not int
            or not 0 <= spec["column"] < 128
        ):
            raise ValueError("invalid reference spec")
    else:
        raise ValueError("unknown field type")
    return {
        key: (list(value) if key == "values" else value) for key, value in spec.items()
    }


def check_value(spec, value, *, row=None):
    """Check a string value against a field spec and return it unchanged."""
    spec = validate_field(spec)
    if type(value) is not str or len(value) > 4096:
        raise ValueError("invalid field value")
    kind = spec["type"]
    if kind == "decimal":
        _decimal(value)
        if _compare(value, spec["min"]) < 0 or _compare(value, spec["max"]) > 0:
            raise ValueError("decimal out of range")
    elif kind == "date":
        if not _DATE.fullmatch(value):
            raise ValueError("invalid date")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("invalid date") from exc
    elif kind == "enum":
        if value not in spec["values"]:
            raise ValueError("invalid enum value")
    else:
        column = spec["column"]
        if (
            type(row) not in (list, tuple)
            or column >= len(row)
            or type(row[column]) is not str
            or value != row[column]
        ):
            raise ValueError("reference mismatch")
    return value
