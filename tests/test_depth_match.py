import math

import pytest

from app.depth_match import apply_shift, choose_step, make_grid, median_step, ncc_shift, resample


@pytest.mark.boundary
def test_steps_and_grid_boundaries():
    assert median_step([2, 1, 1, 0]) == 1
    assert median_step([1]) is None
    assert median_step([0, 0]) is None
    assert choose_step([1], 0.123456) == 0.1235
    assert make_grid(0.500016, 1.499984, 0.5) == [0.5, 1.0, 1.5]
    assert make_grid(0.51, 0.99, 0.5) == []
    assert make_grid(1, 1, 0.5) == [1]


@pytest.mark.edge
@pytest.mark.parametrize("step", [None, 0, -0.5, 0.00001, math.inf, math.nan])
def test_invalid_step(step):
    with pytest.raises(ValueError):
        choose_step([1], step)


@pytest.mark.boundary
def test_interpolation_boundaries():
    assert resample([1, 2, 4], [10, 20, 40], [0, 1, 1.5, 2, 3, 4, 5], max_gap=1) == [
        None, 10, 15, 20, None, 40, None,
    ]
    assert resample([1.00002], [7], [1, 2]) == [7, None]
    assert resample([1, 2], [1, 3], [1.5, 1.6], mode="nearest") == [1, 3]
    assert resample([1, 2], [359, 1], [1.5], period=360) == [0]
    with pytest.raises(ValueError):
        resample([2, 1], [0, 1], [1])


@pytest.mark.boundary
@pytest.mark.parametrize("shift", [1.5, -2.0, 0.0, 0.75, 1.23, -0.3, -1.5])
def test_correlation_recovers_shift(shift):
    depths = make_grid(0, 100, 0.5)
    def signal(d):
        return math.sin(d / 4) + 0.4 * math.cos(d / 2.5)

    result = ncc_shift(depths, [signal(d) for d in depths],
                       depths, [signal(d - shift) for d in depths], 0.5, 5)
    assert result.shift_m == pytest.approx(shift, abs=0.005)
    assert apply_shift([10 + shift], result.shift_m) == pytest.approx([10], abs=0.005)


@pytest.mark.edge
def test_correlation_failure_reasons_and_search_limit():
    depths = make_grid(0, 100, 0.5)
    ref = [math.sin(d / 4) for d in depths]
    target = [math.sin((d - 4.9) / 4) for d in depths]
    assert ncc_shift(depths, ref, depths, target, 0.5, 5).at_limit
    assert ncc_shift(depths, ref, [], [], 0.5, 5).reason == "no_data"
    assert ncc_shift(depths[:5], ref[:5], depths, ref, 0.5, 5).reason == "short_overlap"
    flat = [1] * len(depths)
    assert ncc_shift(depths, flat, depths, flat, 0.5, 5).reason == "flat_signal"


@pytest.mark.boundary
@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("limit,expected", [(0, 0), (0.25, 0), (0.8, 0.5), (1, 1)])
def test_fractional_search_limit(direction, limit, expected):
    depths = make_grid(0, 100, 0.5)
    signal = [math.sin(d / 4) + 0.4 * math.cos(d / 2.5) for d in depths]
    shifted = [d + direction for d in depths]
    result = ncc_shift(depths, signal, shifted, signal, 0.5, limit)
    assert result.shift_m == direction * expected
