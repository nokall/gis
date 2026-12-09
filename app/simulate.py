"""Generate reproducible LAS runs for validation and anomaly demonstrations."""

from __future__ import annotations

import json
import math
from pathlib import Path
from random import Random
from statistics import median

from app.depth_match import median_step
from app.las_reader import read_las
from app.validate import clean_depths, depth_factor, read_limits

_LIMITS = Path(__file__).resolve().parents[1] / "config/reference/limits.csv"


def write_las(path, well, depth_unit, depths, curves):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    step = median_step(depths) or 0
    with path.open("w", encoding="utf-8", newline="\n") as out:
        out.write(
            f"~Version\nVERS. 2.0 : LAS version\nWRAP. NO : One line per row\n"
            f"~Well\nSTRT.{depth_unit} {min(depths):.10f} : Start depth\n"
            f"STOP.{depth_unit} {max(depths):.10f} : Stop depth\n"
            f"STEP.{depth_unit} {step:.10f} : Nominal step\nNULL. -999.25 : Missing\n"
            f"WELL. {well} : Well\n~Curve\nDEPT.{depth_unit} : Depth\n"
        )
        for name, (unit, _) in curves.items():
            out.write(f"{name}.{unit} : {name}\n")
        out.write("~Ascii\n")
        columns = [values for _, values in curves.values()]
        for row in zip(depths, *columns, strict=True):
            out.write(" ".join(f"{value:.10f}" if value is not None else "-999.25" for value in row) + "\n")


def _scale(values):
    center = median(values)
    return 1.4826 * median(abs(value - center) for value in values)


def _numeric(values):
    return values and (len(set(values)) > 20 or any(value != int(value) for value in values))


def make_second_run(src, out, shift_m=1.5, noise=0.02, seed=42, defects=True, step_curve=None) -> dict:
    src, out = Path(src), Path(out)
    if src.resolve() == out.resolve():
        raise ValueError("Для исходного и создаваемого LAS укажите разные файлы.")
    if not math.isfinite(shift_m) or not math.isfinite(noise) or noise < 0:
        raise ValueError("Сдвиг и уровень шума должны быть конечными числами. Уровень шума должен быть неотрицательным.")
    las = read_las(src)
    unit = las.depth_unit
    factor = depth_factor(unit)
    well = las.well.get("WELL") or las.well.get("UWI")
    if not well:
        raise ValueError("В заголовке LAS укажите код скважины в поле WELL или UWI.")
    depths = [row[0] if row else None for row in las.rows]
    ordered_rows = [las.rows[i] for i in clean_depths(depths).keep]
    if not ordered_rows:
        raise ValueError("В замере нет строк с корректной глубиной.")
    depths = [row[0] for row in ordered_rows]
    columns = [
        [row[i] if i < len(row) and row[i] is not None and math.isfinite(row[i]) else None
         for row in ordered_rows]
        for i in range(1, len(las.curves))
    ]
    limits = read_limits(_LIMITS)
    names = [curve["mnemonic"] for curve in las.curves[1:]]
    measured = [[v for v in column if v is not None] for column in columns]
    numeric = [i for i, values in enumerate(measured) if _numeric(values)]
    rng = Random(seed)
    for i in numeric:
        sigma = noise * _scale(measured[i])
        limit = limits.get(names[i])
        lower = limit.min_value if limit and limit.min_value is not None else -math.inf
        upper = limit.max_value if limit and limit.max_value is not None else math.inf
        columns[i] = [
            min(upper, max(lower, value + rng.gauss(0, sigma))) if value is not None and lower <= value <= upper
            else value for value in columns[i]
        ]

    n = len(depths)
    events = []
    protected = set()

    def record(kind, index, col=None, **extra):
        event = {
            "kind": kind, "curve": names[col] if col is not None else None,
            "depth": depths[index] + shift_m / factor,
            "depth_m_corrected": depths[index] * factor,
        }
        events.append(event | extra)

    enabled = defects and n >= 150 and bool(numeric)
    if enabled:
        first = numeric[0]
        low, high = min(measured[first]), max(measured[first])
        amplitude = 0.4 * (high - low)
        limit = limits.get(names[first])
        lower = limit.min_value if limit and limit.min_value is not None else -math.inf
        upper = limit.max_value if limit and limit.max_value is not None else math.inf
        for a, b in ((0.15, 0.24), (0.28, 0.37), (0.41, 0.48)):
            candidates = []
            for j in range(int(a * n), int(b * n)):
                value = columns[first][j]
                if value is None:
                    continue
                window = columns[first][j - 4:j] + columns[first][j + 1:j + 5]
                neighborhood = columns[first][j - 16:j + 17]
                if not amplitude or None in neighborhood:
                    continue
                directions = [delta for delta in (amplitude, -amplitude) if lower <= value + delta <= upper]
                if directions:
                    center = median(window)
                    delta = max(directions, key=lambda offset: abs(value + offset - center))
                    candidates.append((_scale(neighborhood), j, delta))
            if candidates:
                # A defect in a quiet interval stays distinguishable after depth resampling.
                candidates.sort()
                _, j, delta = rng.choice(candidates[:max(1, len(candidates) // 10)])
                columns[first][j] += delta
                record("spike", j, first, value=columns[first][j])
                protected.update((first, k) for k in range(j - 16, j + 17))

        plateau = numeric[1] if len(numeric) > 1 else first
        candidates = [i for i in range(n // 2, int(0.66 * n)) if columns[plateau][i] is not None]
        if candidates:
            start = rng.choice(candidates)
            stop = start + 20
            value = columns[plateau][start]
            columns[plateau][start:stop] = [value] * 20
            protected.update((plateau, i) for i in range(start, stop))
            record("flat", start, plateau, depth_to_m_corrected=depths[stop - 1] * factor, n_points=20)

        if step_curve:
            matches = [
                i for i in numeric if step_curve.upper() in
                {names[i], limits[names[i]].name if names[i] in limits else names[i]}
            ]
            if not matches:
                raise ValueError(f"Не найдена числовая кривая для добавления ступени: {step_curve}.")
            col = matches[0]
            start = int(0.82 * n)
            delta = 12 * _scale(measured[col])
            for i in range(start, n):
                if columns[col][i] is not None:
                    columns[col][i] += delta
                    protected.add((col, i))
            record("step", start, col, delta=delta)

        j = int(0.74 * n)
        value = max(high * 20 + 1000, upper + 1 if math.isfinite(upper) else high + 1)
        columns[first][j] = value
        protected.add((first, j))
        record("out_of_range", j, first, value=value)

        candidates = [
            (col, i) for col, values in enumerate(columns) for i, value in enumerate(values)
            if value is not None and (col, i) not in protected
        ]
        for col, j in rng.sample(candidates, min(25, len(candidates))):
            columns[col][j] = None
            record("missing", j, col)

    order = list(range(n))
    if enabled:
        swap = int(0.92 * n)
        order[swap], order[swap + 1] = order[swap + 1], order[swap]
        record("reorder", swap)
        duplicates = [int(0.1 * n), int(0.86 * n)]
        for index in duplicates:
            record("duplicate_depth", index)
        order.extend(duplicates)

    curves = {}
    for i, curve in enumerate(las.curves[1:]):
        values = [columns[i][row] for row in order[:n]]
        values.extend(columns[i][row] * 1.001 if columns[i][row] is not None else None for row in order[n:])
        curves[curve["mnemonic"]] = curve["unit"], values
    write_las(out, well, unit, [depths[i] + shift_m / factor for i in order], curves)
    truth = {"seed": seed, "well": well, "depth_unit": unit, "shift_m": shift_m, "defects": events}
    out.with_suffix(out.suffix + ".truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return truth


def make_synthetic_well(out, well="SIM-1", n=400, step=0.5, start=1500.0, seed=1):
    if n < 1 or step <= 0:
        raise ValueError("Для генерации замера нужны хотя бы одна строка и положительный шаг.")
    rng = Random(seed)
    gamma = [80 + 18 * math.sin(i / 15) + 10 * math.cos(i / 7) + rng.gauss(0, 0.25)
             for i in range(n)]
    por = [0.20 + 0.035 * math.sin(i / 22) + 0.020 * math.cos(i / 8) for i in range(n)]
    perm = [10 ** (8 * value - 0.5) for value in por]
    res = [10 ** (2.5 - value / 45) for value in gamma]
    curves = {
        "GAMMA": ("gAPI", gamma), "PERM": ("mD", perm), "POROSITY": ("m3/m3", por),
        "RESISTIVITY": ("ohm.m", res), "LITH": ("_", [1 + (i // 35) % 4 for i in range(n)]),
    }
    write_las(out, well, "m", [start + i * step for i in range(n)], curves)
    return Path(out)
