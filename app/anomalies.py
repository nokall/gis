"""Anomaly detectors for depth-aligned logs."""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import median

from app.depth_match import pearson
from app.validate import CurveLimit

MAD_SCALE = 1.4826
EDGE_INFLATION = 1.6
MIN_SEGMENT = 5
KIND_RU = {
    "spike": "\u043e\u0434\u0438\u043d\u043e\u0447\u043d\u044b\u0439 \u0432\u044b\u0431\u0440\u043e\u0441",
    "flat": "\u043f\u043b\u0430\u0442\u043e (\u0437\u0430\u043b\u0438\u043f\u0430\u043d\u0438\u0435)",
    "step": "\u0441\u0442\u0443\u043f\u0435\u043d\u044c \u0443\u0440\u043e\u0432\u043d\u044f",
    "washout": "\u043a\u0430\u0432\u0435\u0440\u043d\u0430 (\u043f\u043b\u043e\u0445\u043e\u0439 \u0441\u0442\u0432\u043e\u043b)",
    "corr": "\u043d\u0430\u0440\u0443\u0448\u0435\u043d\u0438\u0435 \u0441\u0432\u044f\u0437\u0438 \u043a\u0440\u0438\u0432\u044b\u0445",
}


@dataclass(frozen=True)
class Anomaly:
    curve: str
    kind: str
    depth_from: float
    depth_to: float
    score: float
    n_points: int
    detail: str


def _mad(values):
    center = median(values)
    return median(abs(value - center) for value in values)


def _floor(values, eps):
    unique = sorted(set(values))
    resolution = min((b - a for a, b in zip(unique, unique[1:])), default=0.0)
    return max(eps, 0.5 * resolution, 1e-9 * max(1.0, abs(median(values))))


def _groups(flags):
    group = []
    for index, score in flags:
        if group and index > group[-1][0] + 1:
            yield group
            group = []
        group.append((index, score))
    if group:
        yield group


def _intervals(depths, curve, kind, flags, min_length, detail):
    return [
        Anomaly(curve, kind, depths[group[0][0]], depths[group[-1][0]],
                max(score for _, score in group), len(group), detail)
        for group in _groups(flags) if len(group) >= min_length
    ]


def _edge_trend(values, center, neighbors):
    slopes = [
        (values[j] - values[i]) / (j - i)
        for offset, i in enumerate(neighbors) for j in neighbors[offset + 1:]
    ]
    slope = median(slopes)
    return median(values[j] - slope * (j - center) for j in neighbors)


def detect_spikes(depths, values, curve, *, window=9, spike_k=5.0, eps=0.0):
    if len(values) < MIN_SEGMENT:
        return []
    half = max(window // 2, 2)
    residuals = [None] * len(values)
    interior = []
    for i, value in enumerate(values):
        if half <= i < len(values) - half:
            baseline = median(values[i - half:i] + values[i + 1:i + half + 1])
            residuals[i] = value - baseline
            interior.append(abs(residuals[i]))
        else:
            before = list(range(max(0, i - 2 * half), i))
            after = list(range(i + 1, min(len(values), i + 2 * half + 1)))
            neighbors = after if len(after) >= len(before) else before
            if len(neighbors) >= 4:
                residuals[i] = value - _edge_trend(values, i, neighbors)

    floor = _floor(values, eps)
    if interior:
        floor = max(floor, 0.7 * MAD_SCALE * median(interior))
    flags = []
    for i, residual in enumerate(residuals):
        if residual is None:
            continue
        left = max(0, i - 3 * half)
        neighbors = residuals[left:i] + residuals[i + 1:i + 3 * half + 1]
        local = [value for value in neighbors if value is not None]
        scale = MAD_SCALE * _mad(local) if len(local) >= 2 * (MIN_SEGMENT - 1) else 0.0
        inflation = EDGE_INFLATION if i < half or i >= len(values) - half else 1.0
        score = abs(residual) / (max(scale, floor) * inflation)
        if score > spike_k:
            flags.append((i, score))
    result = []
    for group in _groups(flags):
        first, last = group[0][0], group[-1][0]
        detail = "Hampel residual"
        if first < half or last >= len(values) - half:
            detail += " (segment edge)"
        result.append(Anomaly(curve, "spike", depths[first], depths[last],
                              max(score for _, score in group), len(group), detail))
    return result


def detect_flat(depths, values, curve, *, flat_len=12, eps=0.0):
    result = []
    start = 0
    for end in range(1, len(values) + 1):
        if end < len(values) and abs(values[end] - values[start]) <= eps:
            continue
        length = end - start
        if length >= flat_len:
            result.append(Anomaly(curve, "flat", depths[start], depths[end - 1],
                                  length / flat_len, length, "Near-constant interval"))
        start = end
    return result


def detect_steps(depths, values, curve, *, step_k, step_window=15, eps=0.0):
    half = step_window
    if len(values) < 2 * half:
        return []
    floor = _floor(values, eps)
    flags = []
    for i in range(half, len(values) - half + 1):
        left, right = values[i - half:i], values[i:i + half]
        scale = max(MAD_SCALE * max(_mad(left), _mad(right)), floor)
        score = abs(median(right) - median(left)) / scale
        if score > step_k:
            flags.append((i, score))

    result = []
    for group in _groups(flags):
        candidates = range(max(1, group[0][0] - 2), min(len(values), group[-1][0] + 3))
        point = max(candidates, key=lambda j: abs(values[j] - values[j - 1]))
        result.append(Anomaly(curve, "step", depths[point], depths[point],
                              max(score for _, score in group), 1, "Change in window medians"))
    return result


def detect_washout(depths, values, curve, *, washout=0.25, washout_len=3):
    nonmissing = [value for value in values if value is not None]
    if not nonmissing:
        return []
    base = median(nonmissing)
    if base <= 0:
        return []
    flags = []
    for start, stop in _segments(values):
        for i in range(start, stop):
            if values[i] > base * (1 + washout):
                flags.append((i, values[i] / base))
    return _intervals(depths, curve, "washout", flags, washout_len, "Elevated caliper")


def _transform(values, limit):
    if limit.scale == "log":
        return [math.log10(value) if value is not None and value > 0 else None for value in values]
    if limit.kind != "angle":
        return list(values)
    result = []
    previous = None
    for value in values:
        if value is None or previous is None:
            result.append(value)
        else:
            delta = (value - previous + 180) % 360 - 180
            result.append(result[-1] + delta)
        previous = value
    return result


def _segments(values):
    start = 0
    for i in range(len(values) + 1):
        if i < len(values) and values[i] is not None:
            continue
        if i - start >= MIN_SEGMENT:
            yield start, i
        start = i + 1


def detect_pair(depths, values, partner_values, limit, partner, *, corr_window=31):
    left = _transform(values, limit)
    right = _transform(partner_values, partner)
    threshold = 0.0 if limit.corr_min is None else limit.corr_min
    flags = []
    for start in range(len(depths) - corr_window + 1):
        a, b = left[start:start + corr_window], right[start:start + corr_window]
        if None in a or None in b:
            continue
        corr = pearson(a, b)
        if corr is not None and corr < threshold:
            flags.append((start + corr_window // 2, threshold - corr))
    return _intervals(depths, f"{limit.name}~{partner.name}", "corr", flags, 3,
                      "Correlation below threshold")


def detect_curve(depths, values, limit: CurveLimit):
    if limit.kind in {"categorical", "skip"}:
        return []
    values = list(values)
    transformed = _transform(values, limit)
    eps = limit.eps or 0.0
    result = []
    for start, stop in _segments(transformed):
        x, y = depths[start:stop], transformed[start:stop]
        result.extend(detect_spikes(
            x, y, limit.name, window=limit.window or 9,
            spike_k=5.0 if limit.spike_k is None else limit.spike_k, eps=eps,
        ))
        result.extend(detect_flat(x, values[start:stop], limit.name, flat_len=limit.flat_len or 12, eps=eps))
        if limit.step_k is not None:
            result.extend(detect_steps(x, y, limit.name, step_k=limit.step_k, eps=eps))
    if limit.role == "caliper":
        result.extend(detect_washout(
            depths, values, limit.name, washout=0.25 if limit.washout is None else limit.washout,
        ))
    return result


def detect_run(depths, curves, limits):
    result = []
    named_curves = {limits[name].name: values for name, values in curves.items() if name in limits}
    for name, values in named_curves.items():
        limit = limits[name]
        if limit.kind in {"categorical", "skip"}:
            continue
        result.extend(detect_curve(depths, values, limit))
        partner = limits.get(limit.pair)
        if partner and partner.kind == "numeric" and partner.name in named_curves:
            result.extend(detect_pair(depths, values, named_curves[partner.name], limit, partner))
    return sorted(result, key=lambda item: (item.depth_from, item.curve, item.kind))



def find_anomalies(depths: list[float], values: list[float | None], curve: str, window: int = 7) -> list[dict]:
    """Ищет аномалии в одной кривой. Возвращает список словарей."""
    anomalies = []
    
    # Отбрасываем строки, где значение NULL, для анализа
    clean_data = [(d, v) for d, v in zip(depths, values) if v is not None]
    if len(clean_data) < window:
        return anomalies
        
    clean_depths = [x[0] for x in clean_data]
    clean_vals = [x[1] for x in clean_data]
    
    half_w = window // 2
    
    for i in range(half_w, len(clean_vals) - half_w):
        d = clean_depths[i]
        v = clean_vals[i]
        window_vals = clean_vals[i - half_w : i + half_w + 1]
        
        # 1. Поиск одиночного выброса (сильно отличается от медианы соседей)
        median_w = sorted(window_vals)[half_w]
        if curve not in ("LITH", "DEPT"):
            # Простая эвристика: если значение больше медианы в 1.5 раза или меньше в 0.5 раз (для положительных)
            if v > 0 and median_w > 0:
                if v > median_w * 2.0 or v < median_w * 0.5:
                    # Проверяем, что это именно одиночный выброс (соседи не такие)
                    if abs(clean_vals[i-1] - median_w) < abs(v - median_w) * 0.5:
                        anomalies.append({
                            "curve": curve,
                            "depth_from": d,
                            "depth_to": d,
                            "kind": "одиночный выброс"
                        })
                        continue
                        
        # 2. Поиск плато (значение не меняется)
        if len(set(window_vals)) == 1 and curve not in ("LITH", "DEPT"):
            # Чтобы не записывать каждую точку плато, пишем только начало
            if i == half_w or len(set(clean_vals[i - half_w - 1 : i + half_w])) != 1:
                anomalies.append({
                    "curve": curve,
                    "depth_from": d,
                    "depth_to": clean_depths[min(i + 10, len(clean_depths)-1)],
                    "kind": "плато"
                })
                
    return anomalies


from app.db import get_connection

def detect_and_save_anomalies() -> int:
    """Читает sample из БД, ищет аномалии, пишет в anomaly."""
    total_found = 0
    with get_connection() as conn:
        cur = conn.cursor(as_dict=True)
        
        # Берем только те замеры, по которым еще нет аномалий
        cur.execute("""
            SELECT r.id as run_id, w.code as well_code 
            FROM dbo.run r 
            JOIN dbo.well w ON w.id = r.well_id
            WHERE NOT EXISTS (SELECT 1 FROM dbo.anomaly a WHERE a.run_id = r.id)
        """)
        runs = cur.fetchall()
        
        for run in runs:
            run_id = run["run_id"]
            # Получаем список уникальных кривых для этого замера
            cur.execute("SELECT DISTINCT curve FROM dbo.sample WHERE run_id = %s", (run_id,))
            curves = [row["curve"] for row in cur.fetchall()]
            
            for curve in curves:
                if curve in ("LITH", "TIME"): 
                    continue # Пропускаем категориальные и время
                    
                cur.execute("SELECT depth_m, value FROM dbo.sample WHERE run_id = %s AND curve = %s ORDER BY depth_m", (run_id, curve))
                data = cur.fetchall()
                
                depths = [row["depth_m"] for row in data]
                vals = [row["value"] for row in data]
                
                found = find_anomalies(depths, vals, curve)
                total_found += len(found)
                
                # Пишем в базу
                if found:
                    insert_cur = conn.cursor()
                    for a in found:
                        insert_cur.execute("""
                            INSERT INTO dbo.anomaly (run_id, curve, depth_from, depth_to, kind, detected_at)
                            VALUES (%s, %s, %s, %s, %s, GETDATE())
                        """, (run_id, a["curve"], a["depth_from"], a["depth_to"], a["kind"]))
                        
    return total_found