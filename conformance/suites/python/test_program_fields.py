import pytest
from ozma_sdk.program_fields import check_value, validate_field


@pytest.mark.parametrize("value", ["00", "+1", "1e2", "1.", ".1", "NaN", "101"])
def test_decimal_rejects_invalid_or_out_of_range(value):
    with pytest.raises(ValueError):
        check_value({"type": "decimal", "min": "0", "max": "100"}, value)


def test_decimal_is_exact_and_returns_original():
    spec = {"type": "decimal", "min": "0", "max": "100"}
    assert check_value(spec, "99.999") == "99.999"
    assert check_value(spec, "-0") == "-0"
    with pytest.raises(ValueError):
        check_value(
            {
                "type": "decimal",
                "min": "0.0000000000000000001",
                "max": "0.0000000000000000002",
            },
            "0.00000000000000000009",
        )


def test_date_enum_reference():
    assert check_value({"type": "date"}, "2024-02-29") == "2024-02-29"
    for value in ("2023-02-29", "2024-2-09", "2024-02-09T00:00:00"):
        with pytest.raises(ValueError):
            check_value({"type": "date"}, value)
    assert check_value({"type": "enum", "values": ["open", "closed"]}, "open") == "open"
    assert check_value({"type": "reference", "column": 0}, "abc", row=["abc"]) == "abc"
    with pytest.raises(ValueError):
        check_value({"type": "reference", "column": 0}, "abc", row=["def"])


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "decimal", "min": 0, "max": "1"},
        {"type": "decimal", "min": "2", "max": "1"},
        {"type": "enum", "values": ["a", "a"]},
        {"type": "reference", "column": True},
        {"type": "date", "extra": True},
    ],
)
def test_invalid_specs(spec):
    with pytest.raises(ValueError):
        validate_field(spec)
