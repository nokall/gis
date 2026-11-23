from __future__ import annotations

import csv
from pathlib import Path
from app.db import get_connection

def build_report() -> list[dict]:
    """Возвращает сводку по скважинам."""
    sql = """
        WITH s_agg AS (
            SELECT run_id, COUNT(*) AS cnt FROM dbo.sample GROUP BY run_id
        ),
        rej_agg AS (
            SELECT run_id, COUNT(*) AS cnt FROM dbo.rejected GROUP BY run_id
        )
        SELECT
            w.code,
            COALESCE(SUM(s_agg.cnt), 0) AS sample_count,
            COALESCE(SUM(rej_agg.cnt), 0) AS rejected_count
        FROM dbo.well w
        LEFT JOIN dbo.run r      ON r.well_id = w.id
        LEFT JOIN s_agg          ON s_agg.run_id = r.id
        LEFT JOIN rej_agg        ON rej_agg.run_id = r.id
        GROUP BY w.code
        ORDER BY w.code;
    """
    result = []
    with get_connection() as conn:
        cur = conn.cursor(as_dict=True)  # pymssql возвращает строки как словари
        cur.execute(sql)
        result = cur.fetchall()
    return result

def print_report(rows: list[dict]) -> None:
    """Выводит сводку в консоль."""
    if not rows:
        print("База пуста. Сначала выполните ingest.")
        return

    print(f"{'Код скважины':<15} | {'Принято':<10} | {'Отклонено':<10}")
    print("-" * 41)
    for r in rows:
        print(f"{r['code']:<15} | {r['sample_count']:<10} | {r['rejected_count']:<10}")

def export_csv(rows: list[dict], out_path: str = "exchange/out/well_summary.csv") -> None:
    """Сохраняет отчёт в CSV для 1С."""
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        if not rows:
            return
        writer = csv.DictWriter(f, fieldnames=["code", "sample_count", "rejected_count"], delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Отчёт сохранён в {out_path}")