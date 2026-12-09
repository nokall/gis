"""Depth grids, interpolation, and correlation-based log alignment."""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from statistics import median
from typing import Sequence

_TOL = 1e-4


@dataclass(frozen=True)
class ShiftResult:
    shift_m: float = 0.0
    corr: float | None = None
    n_overlap: int = 0
    at_limit: bool = False
    reason: str | None = None


def median_step(depths: Sequence[float]) -> float | None:
    ordered = sorted(depths)
    gaps = [b - a for a, b in zip(ordered, ordered[1:]) if b - a > _TOL]
    return median(gaps) if gaps else None


def choose_step(depths: Sequence[float], requested: float | None = None) -> float:
    step = median_step(depths) if requested is None else requested
    if step is None or not math.isfinite(step) or round(step, 4) <= 0:
        raise ValueError("Не удалось определить положительный конечный шаг глубины.")
    return round(step, 4)


def make_grid(start: float, stop: float, step: float) -> list[float]:
    if not math.isfinite(step) or step <= 0:
        raise ValueError("Шаг сетки должен быть положительным конечным числом.")
    if stop < start:
        return []
    first = math.ceil((start - _TOL) / step)
    last = math.floor((stop + _TOL) / step)
    return [round(index * step, 6) for index in range(first, last + 1)]


def resample(
    depths: Sequence[float], values: Sequence[float], grid: Sequence[float],
    mode: str = "linear", max_gap: float | None = None, period: float | None = None,
    *, counters: dict[str, int] | None = None,
) -> list[float | None]:
    if len(depths) != len(values) or any(b <= a for a, b in zip(depths, depths[1:])):
        raise ValueError("Каждому значению должна соответствовать глубина. Глубины должны строго возрастать.")
    if mode not in {"linear", "nearest"} or (period is not None and period <= 0):
        raise ValueError("Некорректный режим или период интерполяции.")
    if not depths:
        return [None] * len(grid)

    result = []
    for node in grid:
        right = bisect_left(depths, node)
        if right < len(depths) and abs(depths[right] - node) <= _TOL:
            result.append(values[right])
        elif right > 0 and abs(node - depths[right - 1]) <= _TOL:
            result.append(values[right - 1])
        elif right == 0 or right == len(depths):
            result.append(None)
        else:
            left = right - 1
            gap = depths[right] - depths[left]
            if max_gap is not None and gap > max_gap + _TOL:
                result.append(None)
                continue
            if counters is not None:
                counters["reconstructed"] += 1
            t = (node - depths[left]) / gap
            if mode == "nearest":
                result.append(values[left] if t <= 0.5 else values[right])
                continue
            delta = values[right] - values[left]
            if period is not None:
                delta = (delta + period / 2) % period - period / 2
            value = values[left] + delta * t
            result.append(value if period is None else value % period)
    return result


def pearson(left: Sequence[float], right: Sequence[float]) -> float | None:
    if not left or min(left) == max(left) or min(right) == max(right):
        return None
    mean_left = math.fsum(left) / len(left)
    mean_right = math.fsum(right) / len(right)
    a = [value - mean_left for value in left]
    b = [value - mean_right for value in right]
    norm = math.sqrt(math.fsum(x * x for x in a)) * math.sqrt(math.fsum(y * y for y in b))
    return max(-1.0, min(1.0, math.fsum(x * y for x, y in zip(a, b)) / norm)) if norm else None


def ncc_shift(
    ref_depths: Sequence[float], ref_values: Sequence[float | None],
    tgt_depths: Sequence[float], tgt_values: Sequence[float | None],
    step: float, max_shift_m: float, min_overlap: int = 20,
) -> ShiftResult:
    if step <= 0 or not math.isfinite(step) or max_shift_m < 0 or not math.isfinite(max_shift_m):
        raise ValueError("Некорректный шаг или диапазон поиска сдвига.")
    if min_overlap < 2:
        raise ValueError("Для сопоставления нужны хотя бы две общие точки.")
    ref = {round(d / step): v for d, v in zip(ref_depths, ref_values) if v is not None}
    target = {round(d / step): v for d, v in zip(tgt_depths, tgt_values) if v is not None}
    if not ref or not target:
        return ShiftResult(reason="no_data")

    radius = math.floor(math.nextafter(max_shift_m / step, math.inf))
    candidates = {}
    longest = 0
    for offset in range(-radius, radius + 1):
        pairs = [(value, target[i + offset]) for i, value in ref.items() if i + offset in target]
        longest = max(longest, len(pairs))
        if len(pairs) < min_overlap:
            continue
        left, right = zip(*pairs)
        corr = pearson(left, right)
        if corr is not None:
            candidates[offset] = corr, len(pairs)

    if not candidates:
        reason = "short_overlap" if longest < min_overlap else "flat_signal"
        return ShiftResult(n_overlap=longest, reason=reason)
    best = max(candidates, key=lambda offset: (round(candidates[offset][0], 12), -abs(offset)))
    corr, count = candidates[best]
    fraction = 0.0
    if best - 1 in candidates and best + 1 in candidates:
        previous = candidates[best - 1][0]
        following = candidates[best + 1][0]
        curvature = previous - 2 * corr + following
        if curvature < 0:
            fraction = max(-0.5, min(0.5, 0.5 * (previous - following) / curvature))
    shift = max(-max_shift_m, min(max_shift_m, (best + fraction) * step))
    return ShiftResult(shift, corr, count, abs(best) == radius)


def apply_shift(depths: Sequence[float], shift_m: float) -> list[float]:
    return [depth - shift_m for depth in depths]
