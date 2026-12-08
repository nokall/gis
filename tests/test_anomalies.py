import math
from pathlib import Path
from random import Random

import pytest

from app.anomalies import detect_curve, detect_pair, detect_run, detect_spikes, detect_washout
from app.las_reader import read_las
from app.pipeline import process_las
from app.validate import CurveLimit, read_limits


def spike_indexes(anomalies):
    return {i for a in anomalies if a.kind == "spike" for i in range(a.depth_from, a.depth_to + 1)}


@pytest.mark.boundary
@pytest.mark.parametrize("index", [0, 1, 25, 48, 49])
def test_spikes_at_edges_and_on_negative_curves(index):
    values = [-50 + i * 0.1 for i in range(50)]
    values[index] += 250
    assert spike_indexes(detect_curve(list(range(50)), values, CurveLimit("CORC"))) == {index}


@pytest.mark.boundary
def test_flat_length_and_boundaries():
    values = list(range(6)) + [6] * 11 + list(range(7, 17))
    limit = CurveLimit("GR")
    assert all(a.kind != "flat" for a in detect_curve(range(len(values)), values, limit))
    values.insert(6, 6)
    flats = [a for a in detect_curve(range(len(values)), values, limit) if a.kind == "flat"]
    assert [(a.depth_from, a.depth_to, a.n_points) for a in flats] == [(6, 17, 12)]
    assert not detect_spikes(range(25), [20] * 25, "GR")


@pytest.mark.boundary
def test_step_enabled_only_for_configured_curves():
    values = [20 + i % 3 * 0.01 for i in range(24)] + [30 + i % 3 * 0.01 for i in range(24)]
    for threshold in (None, 8):
        limit = CurveLimit("HDEV", step_k=threshold)
        steps = [a.depth_from for a in detect_curve(range(len(values)), values, limit) if a.kind == "step"]
        assert steps == ([24] if threshold else [])


@pytest.mark.edge
def test_angles_logs_and_gaps():
    assert not detect_curve(range(40), [i % 360 for i in range(340, 380)], CurveLimit("AZI1", kind="angle"))
    values = [10 ** (i * 0.1) for i in range(20)] + [None] + [10 ** (3 + i * 0.1) for i in range(20)]
    assert not detect_curve(range(len(values)), values, CurveLimit("RES", scale="log"))
    assert not detect_curve(range(9), [1, 1, 99, 1, None, 1, 1, 1, 1], CurveLimit("GR"))
    values = list(range(20)) + [None, 99] + list(range(22, 42))
    assert 21 in spike_indexes(detect_curve(range(len(values)), values, CurveLimit("GR")))


@pytest.mark.boundary
def test_washout_length():
    for length in (2, 3):
        values = [10] * 10 + [14] * length + [10] * 10
        found = detect_washout(range(len(values)), values, "CADI")
        assert [a.n_points for a in found] == ([3] if length == 3 else [])


@pytest.mark.edge
def test_correlation_flags_opposite_trends_and_skips_constant_windows():
    depths = range(40)
    limit, partner = CurveLimit("PERM", pair="POR"), CurveLimit("POR")
    found = detect_pair(depths, list(depths), [-i for i in depths], limit, partner)
    assert [(a.curve, a.depth_from, a.depth_to) for a in found] == [("PERM~POR", 15, 24)]
    assert not detect_pair(depths, list(depths), [1] * 40, limit, partner)


@pytest.mark.edge
def test_a10_slice_has_no_anomalies():
    limits = read_limits("config/reference/limits.csv")
    run = process_las(read_las(Path(__file__).parent / "data/a10_slice.las"), limits)
    assert not detect_run(run.grid, run.curves, limits)


@pytest.mark.boundary
def test_hampel_quality_on_seeded_noise():
    random = Random(42)
    depths = list(range(400))
    noise_flags = middle_hits = edge_hits = quiet_flags = 0
    for series in range(100):
        noise = [random.gauss(0, 0.5) for i in depths]
        noise_flags += len(spike_indexes(detect_spikes(depths, noise, "GR")))
        signal = [80 + 10 * math.sin(i / 15) + noise[i] for i in depths]
        middle = random.randrange(8, len(depths) - 8)
        altered = signal.copy()
        altered[middle] += 5
        middle_hits += middle in spike_indexes(detect_spikes(depths, altered, "GR"))
        edge = (0, 1, 398, 399)[series % 4]
        altered = signal.copy()
        altered[edge] += 10
        edge_hits += edge in spike_indexes(detect_spikes(depths, altered, "GR"))
        mixed = [80 + 10 * math.sin(i / 15) + (1 if i < 200 else 3) * noise[i] for i in depths]
        quiet_flags += sum(i < 200 for i in spike_indexes(detect_spikes(depths, mixed, "GR")))
    assert noise_flags <= 20
    assert middle_hits >= 90
    assert edge_hits >= 95
    assert quiet_flags == 0



@pytest.mark.edge
def test_thin_resistive_bed_on_log_scale():
    rng = Random(21)
    depths = [i / 10 for i in range(100)]
    values = [
        10 ** (1 + 0.4 * math.exp(-((i - 50) / 6) ** 2) + rng.gauss(0, 0.008))
        for i in range(len(depths))
    ]
    assert not detect_curve(depths, values, CurveLimit("RES", scale="log", spike_k=6))
