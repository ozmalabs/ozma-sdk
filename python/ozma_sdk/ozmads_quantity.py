"""Exact decimal quantities for committed, read-only OzmaDS observations."""

import re

SCHEMA = "org.ozma.data.quantity/1"


def valid_quantity(m):
    return (
        isinstance(m, dict)
        and set(m)
        == {
            "schema",
            "quantity",
            "unit",
            "scope",
            "precision",
            "scale",
            "signed",
            "freshness",
            "provenance",
        }
        and m["schema"] == SCHEMA
        and m["freshness"] == "current"
        and m["provenance"] == "committed-cell"
        and type(m["signed"]) is bool
        and type(m["precision"]) is int
        and 1 <= m["precision"] <= 38
        and type(m["scale"]) is int
        and 0 <= m["scale"] < m["precision"]
        and all(
            isinstance(m[k], str) and re.fullmatch(pattern, m[k])
            for k, pattern in (
                ("quantity", r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[1-9][0-9]{0,5}"),
                ("unit", r"[A-Za-z0-9%][A-Za-z0-9%./_-]{0,31}"),
                ("scope", r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}"),
            )
        )
    )


def valid_decimal(value, *, precision, scale, signed):
    """Check canonical text without a float conversion or decimal context."""
    if not isinstance(value, str) or len(value) > precision + 2:
        return False
    negative = value.startswith("-")
    digits = value[1:] if negative else value
    fraction = rf"\.[0-9]{{{scale}}}" if scale else ""
    return bool(
        (not negative or (signed and digits.strip("0.")))
        and re.fullmatch(
            rf"(?:0|[1-9][0-9]{{0,{precision - scale - 1}}})" + fraction, digits
        )
    )
