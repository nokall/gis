from __future__ import annotations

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