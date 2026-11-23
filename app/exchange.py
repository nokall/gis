import csv
from pathlib import Path
from app.db import get_connection

def export_to_1c(out_dir: str = "exchange/out") -> None:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    
    with get_connection() as conn:
        cur = conn.cursor(as_dict=True)
        
        # 1. Выгрузка сводки по скважинам (well_summary.csv)
        cur.execute("""
            WITH s_agg AS (SELECT run_id, COUNT(*) AS cnt FROM dbo.sample GROUP BY run_id),
                 rej_agg AS (SELECT run_id, COUNT(*) AS cnt FROM dbo.rejected GROUP BY run_id)
            SELECT w.code, 
                   COALESCE(SUM(s_agg.cnt), 0) AS accepted, 
                   COALESCE(SUM(rej_agg.cnt), 0) AS rejected
            FROM dbo.well w
            LEFT JOIN dbo.run r ON r.well_id = w.id
            LEFT JOIN s_agg ON s_agg.run_id = r.id
            LEFT JOIN rej_agg ON rej_agg.run_id = r.id
            GROUP BY w.code
        """)
        summary = cur.fetchall()
        
        summary_path = Path(out_dir) / "well_summary.csv"
        with open(summary_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["code", "accepted", "rejected"], delimiter=";")
            writer.writeheader()
            writer.writerows(summary)
            
        # 2. Выгрузка аномалий (anomalies.csv)
        cur.execute("""
            SELECT w.code AS well, a.curve, a.depth_from, a.depth_to, a.kind, 
                   CONVERT(varchar, a.detected_at, 23) AS detected_at
            FROM dbo.anomaly a
            JOIN dbo.run r ON r.id = a.run_id
            JOIN dbo.well w ON w.id = r.well_id
            ORDER BY w.code, a.depth_from
        """)
        anomalies = cur.fetchall()
        
        anomalies_path = Path(out_dir) / "anomalies.csv"
        with open(anomalies_path, "w", encoding="utf-8-sig", newline="") as f:
            if anomalies:
                writer = csv.DictWriter(f, fieldnames=["well", "curve", "depth_from", "depth_to", "kind", "detected_at"], delimiter=";")
                writer.writeheader()
                writer.writerows(anomalies)
            else:
                # Если пусто, все равно создаем файл с заголовками
                f.write("well;curve;depth_from;depth_to;kind;detected_at\n")
                
    print(f"Выгрузка для 1С завершена в папку {out_dir}")