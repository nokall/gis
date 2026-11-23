import sys
import re
from pathlib import Path
from app.anomalies import detect_and_save_anomalies
from app.exchange import export_to_1c
# Импорты вынесены внутрь функций, чтобы не грузить базу, если запущен просто --help

def cmd_init() -> int:
    from app.db import get_connection
    script = Path("db/init.sql").read_text(encoding="utf-8")
    parts = [p.strip() for p in re.split(r"^\s*GO\s*$", script, flags=re.MULTILINE | re.IGNORECASE) if p.strip()]
    with get_connection(database="master") as conn:
        cur = conn.cursor()
        for part in parts:
            cur.execute(part)
    print("init: схема применена")
    return 0

def cmd_ingest(las_path: str | None = None) -> int:
    from app.ingest import ingest_las
    if not las_path:
        # Если путь не передан, берем первый попавшийся файл из data/raw
        files = list(Path("data/raw").glob("*.las"))
        if not files:
            print("Ошибка: нет LAS-файлов в data/raw")
            return 1
        las_path = str(files[0])
    
    print(f"ingest: обработка {las_path} ...")
    stats = ingest_las(las_path)
    if stats.get("skipped"):
        print("ingest: файл уже был загружен ранее (пропущен)")
    else:
        print(f"ingest: принято {stats['accepted']}, отклонено {stats['rejected']}")
    return 0

def cmd_report() -> int:
    from app.report import build_report, print_report, export_csv
    rows = build_report()
    print_report(rows)
    export_csv(rows)
    return 0

def cmd_simulate() -> int:
    print("simulate: заглушка")
    return 0

def main(argv) -> int:
    if len(argv) < 2:
        print("Использование: python -m app.main <init|ingest|report|simulate>")
        return 1
    
    cmd = argv[1]
    if cmd == "init":
        return cmd_init()
    elif cmd == "ingest":
        path = argv[2] if len(argv) > 2 else None
        return cmd_ingest(path)
    elif cmd == "report":
        return cmd_report()
    elif cmd == "simulate":
        return cmd_simulate()
    elif cmd == "detect":
        return cmd_detect()
    elif cmd == "export1c":
        return cmd_export1c()
    else:
        print(f"Неизвестная команда: {cmd}")
        return 1
    

def cmd_detect() -> int:
    print("detect: поиск аномалий...")
    count = detect_and_save_anomalies()
    print(f"detect: найдено и сохранено {count} аномалий")
    return 0

def cmd_export1c() -> int:
    print("export1c: выгрузка отчетов...")
    export_to_1c()
    return 0




if __name__ == "__main__":
    sys.exit(main(sys.argv))


