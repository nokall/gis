"""Validate a LAS run and align it to a common depth grid."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Sequence

from app.depth_match import apply_shift, choose_step, make_grid, ncc_shift, resample
from app.las_reader import LasData
from app.validate import CurveLimit, check_value, clean_depths, depth_factor

ReferenceLoader = Callable[[str], tuple[Sequence[float], Sequence[float | None]] | None]


SHIFT_REASON_RU = {
    "no_data": "нет данных для сопоставления",
    "short_overlap": "в общей части замеров недостаточно точек",
    "flat_signal": "на общем участке сигнал постоянен, корреляцию вычислить нельзя",
}


class PipelineError(ValueError):
    pass


@dataclass(frozen=True)
class Rejection:
    curve: str | None
    depth_m: float | None
    code: str
    reason: str


@dataclass
class ProcessedRun:
    well_code: str
    source_file: str
    depth_unit: str
    grid_step_m: float
    grid: list[float]
    curves: dict[str, list[float | None]]
    rejections: list[Rejection]
    warnings: list[str]
    shift_m: float
    shift_corr: float | None
    ref_curve: str | None
    stats: dict[str, int | float | bool | None]


def _grid_curves(series, grid, max_gap, shift=0.0, counters=None):
    return {
        name: resample(
            apply_shift(xs, shift), values, grid,
            mode="nearest" if limit.kind == "categorical" else "linear",
            max_gap=max_gap,
            period=360 if limit.kind == "angle" else None, counters=counters,
        )
        for name, (limit, xs, values) in series.items()
    }


def _find_shift(grid, curves, series, loader, step, max_gap, max_shift_m, min_corr, warnings):
    candidates = sorted(
        (name for name, (limit, _, _) in series.items() if limit.kind == "numeric"),
        key=lambda name: (series[name][0].role == "ref", len(series[name][2])),
        reverse=True,
    )
    for name in candidates[:3]:
        reference = loader(name)
        if reference is None:
            continue
        xs, values = (list(column) for column in reference)
        if not xs:
            continue
        valid = [(depth, value) for depth, value in zip(xs, values) if value is not None]
        if not valid:
            continue
        ref_grid = make_grid(xs[0], xs[-1], step)
        ref_x, ref_y = zip(*valid)
        ref_values = resample(ref_x, ref_y, ref_grid, max_gap=max_gap)
        result = ncc_shift(ref_grid, ref_values, grid, curves[name], step, max_shift_m)
        if result.reason:
            warnings.append(f"Кривая {name}: {SHIFT_REASON_RU[result.reason]}.")
            continue
        if series[name][0].role != "ref":
            warnings.append(f"Для сопоставления использована резервная опорная кривая {name}.")
        if result.at_limit:
            warnings.append(f"Кривая {name}: оценка сдвига достигла границы поиска.")
        if result.corr < min_corr:
            warnings.append(f"Кривая {name}: корреляция ниже порога, сдвиг не применён.")
        return name, result
    warnings.append("Не удалось подобрать опорную кривую для сопоставления.")
    return None, None


def process_las(
    las: LasData, limits: dict[str, CurveLimit], source_file: str = "",
    reference_loader: ReferenceLoader | None = None, requested_step: float | None = None,
    max_shift_m: float = 5.0, min_corr: float = 0.5, max_gap_steps: float = 5.0,
) -> ProcessedRun:
    well_code = (las.well.get("WELL") or las.well.get("UWI") or "").strip().upper()
    if not well_code:
        raise PipelineError("В заголовке LAS укажите код скважины в поле WELL или UWI.")
    try:
        factor = depth_factor(las.depth_unit)
        raw_depths = [row[0] * factor if row and row[0] is not None else None for row in las.rows]
        cleaned = clean_depths(raw_depths)
        depths = [raw_depths[index] for index in cleaned.keep]
        if not depths:
            raise ValueError("В замере нет строк с корректной глубиной.")
        step = choose_step(depths, requested_step)
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc

    depth_reasons = {"DUP_DEPTH": "Повтор глубины.", "BAD_DEPTH": "Некорректная глубина."}
    rejections = [
        Rejection(None, raw_depths[index] if code == "DUP_DEPTH" else None, code, depth_reasons[code])
        for index, code in cleaned.dropped
    ]
    warnings = ["Строки замера отсортированы по возрастанию глубины."] if cleaned.reordered else []
    missing = 0
    rejected_values = 0
    series = {}
    unknown = set()
    for column, curve in enumerate(las.curves[1:], 1):
        mnemonic = curve["mnemonic"].upper()
        limit = limits.get(mnemonic)
        if limit is None:
            if mnemonic not in unknown:
                rejections.append(Rejection(mnemonic, None, "UNKNOWN_CURVE", "Кривая отсутствует в справочнике limits.csv."))
                unknown.add(mnemonic)
            continue
        if limit.kind == "skip":
            continue
        name = limit.name
        if name in series:
            warnings.append(f"Повторная кривая {name} пропущена.")
            continue
        xs, values = [], []
        for index, depth in zip(cleaned.keep, depths):
            row = las.rows[index]
            value = row[column] if column < len(row) else None
            if value is None:
                missing += 1
                continue
            error = check_value(value, limit)
            if error:
                rejected_values += 1
                rejections.append(Rejection(name, depth, *error))
            else:
                xs.append(depth)
                values.append(value)
        series[name] = limit, xs, values

    max_gap = max_gap_steps * step
    grid = make_grid(depths[0], depths[-1], step)
    counters = {"reconstructed": 0}
    curves = _grid_curves(series, grid, max_gap, counters=counters)
    ref_curve, estimate = None, None
    shift = 0.0
    if reference_loader is not None:
        ref_curve, estimate = _find_shift(
            grid, curves, series, reference_loader, step, max_gap, max_shift_m, min_corr, warnings,
        )
        if estimate is not None and estimate.corr >= min_corr:
            shift = estimate.shift_m
    if shift:
        grid = make_grid(depths[0] - shift, depths[-1] - shift, step)
        counters["reconstructed"] = 0
        curves = _grid_curves(series, grid, max_gap, shift, counters)
        rejections = [
            replace(item, depth_m=item.depth_m - shift) if item.depth_m is not None else item
            for item in rejections
        ]

    stats = {
        "rows_total": len(las.rows), "rows_kept": len(depths), "depth_dups": cleaned.dups,
        "dropped_rows": len(cleaned.dropped), "missing": missing,
        "accepted": sum(len(values) for _, _, values in series.values()),
        "reconstructed": counters["reconstructed"],
        "rejected": rejected_values, "grid_points": len(grid),
        "depth_reversed": cleaned.reversed_input, "depth_reordered": cleaned.reordered,
        "shift_estimated": estimate.shift_m if estimate else None,
    }
    return ProcessedRun(
        well_code, source_file, las.depth_unit, step, grid, curves, rejections,
        warnings, shift, estimate.corr if estimate else None, ref_curve, stats,
    )
