import json
from pathlib import Path

import pytest

from app import main
from app.anomalies import detect_run
from app.las_reader import read_las
from app.pipeline import process_las
from app.simulate import make_second_run, make_synthetic_well
from app.validate import read_limits

LIMITS = read_limits("config/reference/limits.csv")


@pytest.mark.boundary
def test_synthetic_alignment_and_detection(tmp_path):
    source, output = tmp_path / "source.las", tmp_path / "shifted.las"
    make_synthetic_well(source)
    truth = make_second_run(source, output)
    ref = process_las(read_las(source), LIMITS)
    run = process_las(
        read_las(output), LIMITS,
        reference_loader=lambda name: (ref.grid, ref.curves[name]) if name in ref.curves else None,
    )
    assert run.shift_m == pytest.approx(1.5, abs=0.06)
    assert run.stats["depth_dups"] == 2
    assert run.stats["depth_reordered"]
    assert sum(r.code == "GT_MAX" for r in run.rejections) == 1
    anomalies = detect_run(run.grid, run.curves, LIMITS)
    for event in truth["defects"]:
        kind = event["kind"]
        if kind not in {"spike", "flat"}:
            continue
        name = LIMITS[event["curve"]].name
        tolerance = 0.5 if kind == "spike" else 1.0
        assert any(
            a.kind == kind and a.curve == name
            and abs(a.depth_from - event["depth_m_corrected"]) <= tolerance
            and abs(a.depth_to - event.get("depth_to_m_corrected", event["depth_m_corrected"])) <= tolerance
            for a in anomalies
        ), (event, anomalies)


@pytest.mark.edge
def test_generator_determinism_and_truth(tmp_path):
    source, a, b = [tmp_path / name for name in ("source.las", "a.las", "b.las")]
    make_synthetic_well(source)
    truth = make_second_run(source, a)
    assert make_second_run(source, b) == truth
    assert a.read_bytes() == b.read_bytes()
    assert a.with_suffix(".las.truth.json").read_bytes() == b.with_suffix(".las.truth.json").read_bytes()
    assert json.loads(a.with_suffix(".las.truth.json").read_text()) == truth
    assert len([e for e in truth["defects"] if e["kind"] == "spike"]) == 3
    las = read_las(a)
    for event in truth["defects"]:
        if event["kind"] not in {"spike", "out_of_range", "missing"}:
            continue
        row = next(row for row in las.rows if row[0] == pytest.approx(event["depth"]))
        i = next(i for i, curve in enumerate(las.curves) if curve["mnemonic"] == event["curve"])
        if event["kind"] == "missing":
            assert row[i] is None
        else:
            assert row[i] == pytest.approx(event["value"])


@pytest.mark.edge
def test_no_defects_and_short_feet_file(tmp_path):
    src = make_synthetic_well(tmp_path / "src.las")
    assert make_second_run(src, tmp_path / "clean.las", defects=False)["defects"] == []
    feet = Path(__file__).parent / "data/nursery_slice.las"
    out = tmp_path / "feet.las"
    assert make_second_run(feet, out, noise=0)["defects"] == []
    las = read_las(out)
    assert las.depth_unit.upper() == "F"
    assert len(las.rows) == 13
    assert las.rows[0][0] == pytest.approx(read_las(feet).rows[-1][0] + 1.5 / 0.3048)



@pytest.mark.edge
def test_simulate_cli_can_disable_defects(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "RAW", tmp_path)
    source = make_synthetic_well(tmp_path / "source.las")
    assert main.main(["simulate", "--src", str(source), "--no-defects"]) == 0
    truth = json.loads((tmp_path / "source_sim.las.truth.json").read_text(encoding="utf-8"))
    assert truth["defects"] == []
