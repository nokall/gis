from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.db import get_connection
from app.las_reader import read_las
from app.validate import read_limits, validate_depth_sequence, validate_point


def insert_chunks(cur, table: str, columns: list[str], data: list[tuple], chunk_size: int = 500):
    """Вставляет данные пачками (мультистрочный INSERT)."""
    for i in range(0, len(data), chunk_size):
        chunk = data[i:i + chunk_size]
        if not chunk:
            continue
        
        # Формируем строку вида: (%s, %s, %s, %s), (%s, %s, %s, %s) ...
        placeholders = ",".join(["(" + ",".join(["%s"] * len(columns)) + ")"] * len(chunk))
        # Разворачиваем список кортежей в плоский список значений
        flat_values = [val for row in chunk for val in row]
        
        sql = f"INSERT INTO {table} ({','.join(columns)}) VALUES {placeholders}"
        cur.execute(sql, tuple(flat_values))


def ingest_las(las_path: str, limits_path: str = "config/reference/limits.csv") -> dict[str, int]:
    data = read_las(las_path)
    limits = read_limits(limits_path)

    well_code = data.well.get("WELL") or data.well.get("UWI") or Path(las_path).stem.upper()
    units = "ft" if data.well.get("STRT", "").upper() == "F" or "F" in _curve_unit(data, "DEPT") else "m"
    step_raw = data.well.get("STEP", "")
    try:
        step_m = float(step_raw)
    except ValueError:
        step_m = None

    depths = [row[0] for row in data.rows if row and row[0] is not None]
    depth_errors = validate_depth_sequence(depths)

    # Подготовка данных в памяти
    samples_to_insert = []
    rejections_to_insert = []

    for ci, curve in enumerate(data.curves):
        mnem = curve["mnemonic"]
        if mnem == "DEPT":
            continue
        for ri, row in enumerate(data.rows):
            if ri >= len(depths):
                continue
            depth = depths[ri]
            value = row[ci] if ci < len(row) else None
            reasons = validate_point(mnem, value, limits)
            
            if reasons:
                rejections_to_insert.append((mnem, depth, "; ".join(reasons)))
            else:
                samples_to_insert.append((mnem, depth, value))

    stats = {
        "accepted": len(samples_to_insert),
        "rejected": len(rejections_to_insert),
        "depth_warnings": len(depth_errors)
    }

    with get_connection() as conn:
        cur = conn.cursor()

        # 1) скважина: upsert по коду
        cur.execute("SELECT id FROM dbo.well WHERE code = %s", (well_code,))
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "INSERT INTO dbo.well (code, name, unit) VALUES (%s, %s, %s)",
                (well_code, well_code, units),
            )
            cur.execute("SELECT id FROM dbo.well WHERE code = %s", (well_code,))
            well_id = cur.fetchone()[0]
        else:
            well_id = row[0]

        # 2) замер: дедупликация
        source_file = Path(las_path).name
        cur.execute(
            "SELECT id FROM dbo.run WHERE well_id = %s AND source_file = %s",
            (well_id, source_file),
        )
        run_row = cur.fetchone()
        if run_row is not None:
            return {"accepted": 0, "rejected": 0, "skipped": 1}
            
        cur.execute(
            "INSERT INTO dbo.run (well_id, source_file, uploaded_at, step_m, units) "
            "VALUES (%s, %s, %s, %s, %s)",
            (well_id, source_file, datetime.utcnow(), step_m, units),
        )
        cur.execute("SELECT SCOPE_IDENTITY()")
        run_id = int(cur.fetchone()[0])

        # 3) Пакетная вставка чанками
        if samples_to_insert:
            samples_with_run = [(run_id, mnem, depth, val) for mnem, depth, val in samples_to_insert]
            insert_chunks(cur, "dbo.sample", ["run_id", "curve", "depth_m", "value"], samples_with_run)

        if rejections_to_insert:
            rejections_with_run = [(run_id, mnem, depth, reason) for mnem, depth, reason in rejections_to_insert]
            insert_chunks(cur, "dbo.rejected", ["run_id", "curve", "depth_m", "reason"], rejections_with_run)

    return stats


def _curve_unit(data, mnemonic: str) -> str:
    for c in data.curves:
        if c["mnemonic"] == mnemonic:
            return c.get("unit", "")
    return ""