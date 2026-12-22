"""Exact decimal quantities for committed, read-only OzmaDS observations."""

import re
import time

SCHEMA = "org.ozma.data.quantity/1"


def valid_quantity(m):
    return (
        isinstance(m, dict)
        and set(m)
        == (
            {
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
            | (
                {"publisher", "retention"}
                | ({"statistic"} if "statistic" in m else set())
                if m.get("provenance") == "publisher"
                else set()
            )
        )
        and m["schema"] == SCHEMA
        and (m["freshness"] == "current" or valid_policy(m["freshness"]))
        and (
            m["provenance"] == "committed-cell"
            or (
                m["provenance"] == "publisher"
                and valid_policy(m["freshness"])
                and (
                    (m["retention"] == "latest" and "statistic" not in m)
                    or (
                        type(m["retention"]) is int
                        and 2 <= m["retention"] <= 256
                        and m.get("statistic", "mean") in ("minimum", "maximum", "mean")
                    )
                )
                and isinstance(m["publisher"], str)
                and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", m["publisher"])
            )
        )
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


def valid_policy(policy):
    return (
        isinstance(policy, dict)
        and set(policy) == {"maxAgeMs", "quality"}
        and type(policy["maxAgeMs"]) is int
        and 1000 <= policy["maxAgeMs"] <= 86400000
        and policy["quality"] in ("good", "verified")
    )


def timed(measure):
    return isinstance(measure, dict) and isinstance(measure.get("freshness"), dict)


def observation(measure, timestamp, quality):
    """Derive the absolute deadline locally; never extend it on refresh."""
    policy = measure["freshness"]
    if type(timestamp) is not int or quality != policy["quality"]:
        return None
    expires = timestamp + policy["maxAgeMs"]
    if not timestamp <= time.time_ns() // 1_000_000 < expires:
        return None
    return dict(observedAtMs=timestamp, quality=quality, expiresAtMs=expires)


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
