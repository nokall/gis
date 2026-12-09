"""CSV exchange with 1C."""

import csv
import re
import json
from tempfile import NamedTemporaryFile
from io import StringIO
from pathlib import Path

from app import db, storage
from app.anomalies import KIND_RU
from app.report import export_csv

ANOMALY_FIELDS = (
    "well", "curve", "depth_from", "depth_to", "kind", "detected_at",
    "kind_code", "score", "n_points", "details", "source_file",
)


def safe_name(code):
    return re.sub(r"[^A-Za-z0-9_-]", "_", code)


def export_suffix(well):
    return f"_{safe_name(well.strip().upper())}" if well is not None else ""


def anomaly_csv(rows):
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=ANOMALY_FIELDS, delimiter=";", extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        code = row["kind"]
        date = row["detected_at"]
        writer.writerow(dict(
            row, kind=KIND_RU.get(code, code), kind_code=code, detected_at=str(date)[:10] if date else "",
        ))
    return stream.getvalue().encode("utf-8-sig")


def export_to_1c(well=None, out_dir="exchange/out"):
    with db.transaction() as conn:
        cur = conn.cursor(as_dict=True)
        storage.lock_registry(cur)
        rows = storage.summary(cur, well)
        anomalies = storage.fetch_anomalies(cur, well)
    out_dir = Path(out_dir)
    suffix = export_suffix(well)
    summary = export_csv(rows, out_dir / f"well_summary{suffix}.csv")
    anomalies_path = out_dir / f"anomalies{suffix}.csv"
    anomalies_path.write_bytes(anomaly_csv(anomalies))
    # Publish both tables as one indivisible snapshot for the register importer.
    snapshot = {
        "version": 1, "scope": well.strip().upper() if well is not None else None,
        "wells": rows,
        "intervals": [dict(row, kind=KIND_RU.get(row["kind"], row["kind"]),
                           detected_at=str(row["detected_at"])[:10]) for row in anomalies],
    }
    destination = out_dir / f"gis_snapshot{suffix}.json"
    stream = NamedTemporaryFile(dir=out_dir, delete=False, mode="w", encoding="utf-8")
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(snapshot, stream, ensure_ascii=False, allow_nan=False)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return summary, anomalies_path
