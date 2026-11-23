from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class CurveLimit:
    mnemonic: str
    unit: str
    min_value: float | None
    max_value: float | None


def read_limits(path: str) -> dict[str, CurveLimit]:
    limits: dict[str, CurveLimit] = {}
    with open(path, encoding="utf-8") as f:
        header = f.readline().strip().split(";")
        for line in f:
            if not line.strip():
                continue
            parts = line.strip().split(";")
            row = dict(zip(header, parts))
            mnem = row["mnemonic"].upper()
            limits[mnem] = CurveLimit(
                mnemonic=mnem,
                unit=row.get("unit", ""),
                min_value=_to_float_or_none(row.get("min")),
                max_value=_to_float_or_none(row.get("max")),
            )
    return limits


def _to_float_or_none(v: str | None) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def validate_depth_sequence(depths: list[float]) -> list[str]:
    """Проверка монотонности и дублей глубин. Возвращает список ошибок."""
    errors: list[str] = []
    seen: set[float] = set()
    for i, d in enumerate(depths):
        if math.isnan(d) or math.isinf(d):
            errors.append(f"глубина {i}: не число")
            continue
        if d in seen:
            errors.append(f"дубль глубины: {d}")
        seen.add(d)
    if len(depths) >= 2:
        if all(depths[i] < depths[i + 1] for i in range(len(depths) - 1)):
            pass
        elif all(depths[i] > depths[i + 1] for i in range(len(depths) - 1)):
            pass
        else:
            errors.append("немонотонная последовательность глубин")
    return errors


def validate_point(curve: str, value: float | None, limits: dict[str, CurveLimit]) -> list[str]:
    """Проверка одной точки. Возвращает список причин отклонения (пустой — точка валидна)."""
    reasons: list[str] = []
    if value is None:
        reasons.append("NULL")
        return reasons
    if math.isnan(value) or math.isinf(value):
        reasons.append("не число")
        return reasons
    lim = limits.get(curve)
    if lim is None:
        reasons.append(f"кривая {curve} не описана в limits.csv")
        return reasons
    if lim.min_value is not None and value < lim.min_value:
        reasons.append(f"ниже минимума ({value} < {lim.min_value})")
    if lim.max_value is not None and value > lim.max_value:
        reasons.append(f"выше максимума ({value} > {lim.max_value})")
    return reasons