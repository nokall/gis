"""Console and CSV well summaries."""

import csv
from pathlib import Path

from app import db, storage

SUMMARY_FIELDS = ("code", "accepted", "rejected", "missing", "anomalies", "quality_ratio", "runs", "last_shift_m", "reconstructed")


def build_report(well=None):
    with db.connection() as conn:
        return storage.summary(conn.cursor(as_dict=True), well)


def print_report(rows):
    if not rows:
        print("База пуста. Сначала выполните ingest.")
        return
    print(
        f"{'Скважина':<16} {'Замеры':>7} {'Принято':>9} {'Отклонено':>10} "
        f"{'На сетке восстановлено':>22} {'Пропуски':>8} {'Аномалии':>9} {'Качество':>8} {'Сдвиг, м':>9}"
    )
    for row in rows:
        ratio = row["quality_ratio"]
        shift = row["last_shift_m"]
        quality = f"{ratio:.1%}" if ratio is not None else "—"
        offset = f"{shift:+.3f}" if shift is not None else "—"
        print(
            f"{row['code']:<16} {row['runs']:>7} {row['accepted'] if row['accepted'] is not None else '—':>9} {row['rejected'] if row['rejected'] is not None else '—':>10} "
            f"{row['reconstructed'] if row['reconstructed'] is not None else '—':>22} {row['missing']:>8} {row['anomalies']:>9} {quality:>8} {offset:>9}"
        )


def export_csv(rows, path="exchange/out/well_summary.csv"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=SUMMARY_FIELDS, delimiter=";", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path
