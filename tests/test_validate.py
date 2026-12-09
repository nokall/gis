import math

import pytest

from app.validate import CurveLimit, check_value, clean_depths, depth_factor, read_limits


@pytest.mark.boundary
@pytest.mark.parametrize(
    ("value", "code"),
    [(1, None), (0.999, "LT_MIN"), (3, None), (3.001, "GT_MAX"),
     (math.nan, "NAN"), (math.inf, "NAN"), (None, "NULL"), (1.5, "NOT_INT")],
)
def test_value_limits(value, code):
    kind = "categorical" if code == "NOT_INT" else "numeric"
    result = check_value(value, CurveLimit("LITH", min_value=1, max_value=3, kind=kind))
    assert (result[0] if result else None) == code


@pytest.mark.edge
def test_limits_accept_bom_comma_and_alias(tmp_path):
    path = tmp_path / "limits.csv"
    path.write_text("mnemonic;alias;min\nGamma;GR;0,5\n", encoding="utf-8-sig")
    limits = read_limits(path)
    assert limits["GR"] is limits["GAMMA"]
    assert limits["GR"].min_value == 0.5
    assert limits["GR"].name == "GR"


@pytest.mark.edge
@pytest.mark.parametrize("row", ["X;;oops;numeric", "X;;;unknown", ";X;;numeric", "X;GR;;numeric"])
def test_invalid_limit_reports_line(tmp_path, row):
    path = tmp_path / "limits.csv"
    path.write_text(f"mnemonic;alias;min;kind\nGamma;GR;;numeric\n{row}\n")
    with pytest.raises(ValueError, match=r"limits.csv, строка 3"):
        read_limits(path)


@pytest.mark.edge
@pytest.mark.parametrize(
    ("depths", "keep", "dropped", "reverse", "reorder"),
    [
        ([], [], [], False, False),
        ([2], [0], [], False, False),
        ([3, 2, 1], [2, 1, 0], [], True, False),
        ([1, 1.0000001, 2], [0, 2], [(1, "DUP_DEPTH")], False, False),
        ([2, 3, 1], [2, 0, 1], [], False, True),
        ([None, math.nan, math.inf, 2], [3], [(0, "BAD_DEPTH"), (1, "BAD_DEPTH"), (2, "BAD_DEPTH")], False, False),
    ],
)
def test_clean_depths(depths, keep, dropped, reverse, reorder):
    result = clean_depths(depths)
    assert (result.keep, result.dropped, result.reversed_input, result.reordered) == (keep, dropped, reverse, reorder)
    assert result.dups == sum(code == "DUP_DEPTH" for _, code in dropped)


@pytest.mark.boundary
@pytest.mark.parametrize(("unit", "factor"), [("m", 1), (".F.", 0.3048), ("ft", 0.3048)])
def test_depth_units(unit, factor):
    assert depth_factor(unit) == factor


@pytest.mark.edge
@pytest.mark.parametrize("unit", ["", "km"])
def test_invalid_depth_unit(unit):
    with pytest.raises(ValueError, match="единица глубины"):
        depth_factor(unit)
