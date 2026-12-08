from pathlib import Path

import pytest

from app.las_reader import LasError, read_las


DATA = Path(__file__).parent / "data"
HEADER = """~V
VERS. 2.0:
WRAP. NO:
~W
STRT.M 100:
STOP .m 101 :
DATE. 2024-10-09 18:32:15 : Export
COMP. : Company
NULL. -999.25:
"""
CURVES = """~C
DEPT.M : 1 DEPTH
RES .ohm.m : Resistivity
API1 .DEG. : Azimuth
"""
ROWS = """~Ascii
100 -999.25 invalid
101 11 180
"""


def write_las(tmp_path, contents):
    path = tmp_path / "input.las"
    path.write_text(contents, encoding="utf-8")
    return path


@pytest.mark.boundary
def test_header_variants_and_missing_values(tmp_path):
    las = read_las(write_las(tmp_path, HEADER + CURVES + ROWS))

    assert las.well["STRT"] == "100"
    assert las.well_units["STRT"] == "M"
    assert las.well_units["STOP"] == "m"
    assert las.well["DATE"] == "2024-10-09 18:32:15"
    assert las.well["COMP"] == ""
    assert las.depth_unit == "M"
    assert las.curves == [
        {"mnemonic": "DEPT", "unit": "M", "description": "DEPTH"},
        {"mnemonic": "RES", "unit": "ohm.m", "description": "Resistivity"},
        {"mnemonic": "API1", "unit": "DEG", "description": "Azimuth"},
    ]
    assert las.rows == [[100.0, None, None], [101.0, 11.0, 180.0]]


@pytest.mark.edge
@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("", "~V"),
        (HEADER[HEADER.index("~W"):] + CURVES + ROWS, "~V"),
        (HEADER.replace("VERS. 2.0:", "") + CURVES + ROWS, "VERS"),
        (HEADER.replace("2.0", "1.2") + CURVES + ROWS, "1.2"),
        (HEADER.replace("2.0", "3.0") + CURVES + ROWS, "3.0"),
        (HEADER.replace("NO", "YES") + CURVES + ROWS, "WRAP YES"),
        (HEADER + ROWS, "~C"),
        (HEADER + CURVES, "~A"),
        (HEADER + CURVES + "~A", "~A"),
    ],
)
def test_invalid_las(tmp_path, contents, message):
    with pytest.raises(LasError, match=message):
        read_las(write_las(tmp_path, contents))


@pytest.mark.boundary
def test_depth_unit_falls_back_to_start(tmp_path):
    las = read_las(write_las(tmp_path, HEADER + CURVES.replace("DEPT.M", "DEPT.") + ROWS))
    assert las.depth_unit == "M"


@pytest.mark.boundary
def test_a10_slice():
    las = read_las(DATA / "a10_slice.las")
    assert las.well["WELL"] == "A10"
    assert float(las.well["STEP"]) == 0
    assert las.depth_unit.lower() == "m"
    assert len(las.rows) == 57
    assert all(value is None for value in las.rows[0][1:])


@pytest.mark.boundary
def test_nursery_slice():
    las = read_las(DATA / "nursery_slice.las")
    assert las.depth_unit.upper() == "F"
    assert len(las.rows) == 13
    assert las.rows[0][0] > las.rows[-1][0]
    assert "TIME" in {curve["mnemonic"] for curve in las.curves}
