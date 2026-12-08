from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass
class CurveLimit:
    mnemonic: str
    unit: str = ""
    min_value: float | None = None
    max_value: float | None = None
    alias: str | None = None
    kind: str = "numeric"
    scale: str = "lin"
    role: str | None = None
    pair: str | None = None
    eps: float | None = None
    spike_k: float | None = None
    window: int | None = None
    flat_len: int | None = None
    step_k: float | None = None
    corr_min: float | None = None
    washout: float | None = None

    @property
    def name(self) -> str:
        return (self.alias or self.mnemonic).upper()


@dataclass
class DepthClean:
    keep: list[int]
    dropped: list[tuple[int, str]]
    reversed_input: bool
    reordered: bool
    dups: int


def _number(row: dict, key: str, cast=float):
    raw = row.get(key)
    if not raw:
        return None
    value = cast(raw.replace(",", "."))
    if not math.isfinite(value):
        raise ValueError(f"{key} must be finite")
    if key in {"window", "flat_len"} and value <= 0:
        raise ValueError(f"{key} must be positive")
    return value


def read_limits(path: str | Path) -> dict[str, CurveLimit]:
    limits = {}
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        for raw in reader:
            try:
                if None in raw:
                    raise ValueError("too many columns")
                row = {key: (value or "").strip() for key, value in raw.items()}
                mnemonic = row.get("mnemonic", "").upper()
                alias = row.get("alias", "").upper() or None
                kind = row.get("kind") or "numeric"
                scale = row.get("scale") or "lin"
                if not mnemonic:
                    raise ValueError("mnemonic is required")
                if kind not in {"numeric", "categorical", "angle", "skip"}:
                    raise ValueError(f"unknown kind: {kind}")
                if scale not in {"lin", "log"}:
                    raise ValueError(f"unknown scale: {scale}")
                keys = {mnemonic, alias or mnemonic}
                if keys.intersection(limits):
                    raise ValueError(f"duplicate mnemonic or alias: {mnemonic}")
                limit = CurveLimit(
                    mnemonic=mnemonic, unit=row.get("unit", ""), alias=alias,
                    min_value=_number(row, "min"), max_value=_number(row, "max"),
                    kind=kind, scale=scale, role=row.get("role") or None,
                    pair=(row.get("pair") or "").upper() or None,
                    eps=_number(row, "eps"), spike_k=_number(row, "spike_k"),
                    window=_number(row, "window", int), flat_len=_number(row, "flat_len", int),
                    step_k=_number(row, "step_k"), corr_min=_number(row, "corr_min"),
                    washout=_number(row, "washout"),
                )
                limits.update(dict.fromkeys(keys, limit))
            except ValueError as exc:
                raise ValueError(f"limits.csv, строка {reader.line_num}: {exc}") from exc
    return limits


def check_value(value: float | None, lim: CurveLimit) -> tuple[str, str] | None:
    if value is None:
        return "NULL", "NULL"
    if not math.isfinite(value):
        return "NAN", "Non-finite value"
    if lim.kind == "categorical" and value != int(value):
        return "NOT_INT", f"Expected an integer, got {value}"
    if lim.min_value is not None and value < lim.min_value:
        return "LT_MIN", f"{value} < {lim.min_value}"
    if lim.max_value is not None and value > lim.max_value:
        return "GT_MAX", f"{value} > {lim.max_value}"
    return None


def depth_factor(unit: str) -> float:
    name = unit.strip().strip(".").lower()
    if name in {"m", "meter", "meters", "metre", "metres", "\u043c"}:
        return 1.0
    if name in {"f", "ft", "feet", "foot"}:
        return 0.3048
    raise ValueError(f"Unknown depth unit: {unit!r}")


def clean_depths(depths: Sequence[float | None], ndigits: int = 6) -> DepthClean:
    seen = set()
    keep = []
    dropped = []
    dups = 0
    for index, depth in enumerate(depths):
        if depth is None or not math.isfinite(depth):
            dropped.append((index, "BAD_DEPTH"))
            continue
        key = round(depth, ndigits)
        if key in seen:
            dropped.append((index, "DUP_DEPTH"))
            dups += 1
            continue
        seen.add(key)
        keep.append(index)

    ordered = sorted(keep, key=depths.__getitem__)
    reversed_input = len(keep) > 1 and ordered == keep[::-1]
    return DepthClean(ordered, dropped, reversed_input, ordered != keep and not reversed_input, dups)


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
    if value is None:
        return ["NULL"]
    if not math.isfinite(value):
        return ["Non-finite value"]
    limit = limits.get(curve.upper())
    if limit is None:
        return [f"Unknown curve: {curve}"]
    error = check_value(value, limit)
    return [error[1]] if error else []
