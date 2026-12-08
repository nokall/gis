"""Reconstruct a stored grid and persist the detected intervals."""

from app import db, storage
from app.anomalies import detect_run
from app.ingest import DEFAULT_LIMITS
from app.validate import read_limits


def rebuild_grid(rows, step, grid_start=None, grid_points=None):
    if not rows:
        return [], {}
    indexed = [(round(row["depth_m"] / step), row) for row in rows]
    start = min(i for i, _ in indexed) if grid_start is None else round(grid_start / step)
    count = max(i for i, _ in indexed) - start + 1 if grid_points is None else grid_points
    grid = [round(i * step, 6) for i in range(start, start + count)]
    curves = {}
    for i, row in indexed:
        if row["curve"] not in curves:
            curves[row["curve"]] = [None] * count
        curves[row["curve"]][i - start] = row["value"]
    return grid, curves


def detect_and_save_anomalies(well=None, force=False, limits_path=None):
    limits = read_limits(limits_path or DEFAULT_LIMITS)
    counts = {}
    with db.transaction() as conn:
        cur = conn.cursor(as_dict=True)
        storage.lock_registry(cur)
        for run in storage.runs_for_detection(cur, well, force):
            samples = storage.load_run_curves(cur, run["schema_name"], run["id"])
            depths, curves = rebuild_grid(samples, run["step_m"], run["grid_start_m"], run["grid_points"])
            anomalies = detect_run(depths, curves, limits)
            storage.save_anomalies(cur, run["schema_name"], run["id"], anomalies)
            code = run["code"]
            counts[code] = counts.get(code, 0) + len(anomalies)
    return counts
