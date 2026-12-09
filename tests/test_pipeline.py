from math import cos, sin
from pathlib import Path

import pytest

from app.las_reader import LasData, read_las
from app.pipeline import PipelineError, process_las
from app.validate import read_limits

LIMITS = read_limits("config/reference/limits.csv")
DATA = Path(__file__).parent / "data"


def make_las(rows, names=("Gamma",), unit="m"):
    curves = [{"mnemonic": "DEPT", "unit": unit}]
    curves.extend({"mnemonic": name, "unit": ""} for name in names)
    return LasData("2.0", "NO", {"WELL": "test"}, curves, rows, -999.25)


@pytest.mark.edge
def test_short_nursery_slice_is_converted_and_reversed():
    run = process_las(read_las(DATA / "nursery_slice.las"), LIMITS)
    assert run.well_code == "NURSERY-1"
    assert run.depth_unit.upper() == "F"
    assert run.grid_step_m == 0.1
    assert run.stats["depth_reversed"]
    assert run.grid == sorted(run.grid)
    assert 1000 < run.grid[0] < run.grid[-1] < 1010
    assert "TIME" not in run.curves


@pytest.mark.edge
def test_cleaning_preserves_row_association_and_counts_missing():
    las = make_las(
        [[2, None, 1, None], [], [3, 60, 2, None], [2, 33, 3, None], [1, 50, 0, None]],
        ("Gamma", "TIME", "UNKNOWN"),
    )
    run = process_las(las, LIMITS)
    assert run.stats["rows_kept"] == 3
    assert "Строки замера отсортированы по возрастанию глубины." in run.warnings
    assert run.stats["depth_reordered"]
    assert run.stats["missing"] == 1
    assert run.stats["accepted"] == 2
    assert run.stats["rejected"] == 0
    assert run.stats["reconstructed"] == 1
    assert run.stats["depth_dups"] == 1
    assert run.curves == {"GR": [50, 55, 60]}
    assert [item.code for item in run.rejections] == ["BAD_DEPTH", "DUP_DEPTH", "UNKNOWN_CURVE"]


@pytest.mark.edge
@pytest.mark.parametrize("las", [make_las([[1, 1]], unit="km"), make_las([[None, 1]])])
def test_bad_input_raises_pipeline_error(las):
    with pytest.raises(PipelineError):
        process_las(las, LIMITS)


@pytest.mark.boundary
def test_reference_alignment_and_low_correlation():
    depths = [i * 0.5 for i in range(200)]
    def signal(d):
        return 80 + 10 * sin(d / 4) + 4 * cos(d / 2.5)

    las = make_las([[d + 1.5, signal(d)] for d in depths])
    ref = lambda name: (depths, [signal(d) for d in depths]) if name == "GR" else None
    unaligned = process_las(las, LIMITS)
    assert unaligned.shift_m == 0
    aligned = process_las(las, LIMITS, reference_loader=ref)
    assert aligned.shift_m == pytest.approx(1.5, abs=0.005)
    assert aligned.ref_curve == "GR"
    assert aligned.grid[1] == pytest.approx(round(aligned.grid[1] / 0.5) * 0.5)
    missing = process_las(las, LIMITS, reference_loader=lambda name: None)
    assert missing.shift_m == 0
    low = process_las(las, LIMITS, reference_loader=ref, max_shift_m=0.5, min_corr=0.999)
    assert low.shift_m == 0
    assert low.stats["shift_estimated"] == 0.5
    assert low.shift_corr < 0.999
    assert any("границы поиска" in warning for warning in low.warnings)


@pytest.mark.boundary
def test_restored_values_do_not_hide_missing_or_invalid_source_measurements():
    run = process_las(make_las([[1, 50], [2, -50000], [3, None], [4, 80]]), LIMITS)
    assert run.stats["accepted"] == 2
    assert run.stats["rejected"] == run.stats["missing"] == 1
    assert run.stats["reconstructed"] == 2
    assert run.curves["GR"] == [50, 60, 70, 80]
