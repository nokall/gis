import re
import sys
from pathlib import Path


def cmd_init() -> int:
    from app.db import get_connection

    script = Path("db/init.sql").read_text(encoding="utf-8")
    parts = [
        p.strip()
        for p in re.split(r"^\s*GO\s*$", script, flags=re.MULTILINE | re.IGNORECASE)
        if p.strip()
    ]
    with get_connection(database="master") as conn:
        cur = conn.cursor()
        for part in parts:
            cur.execute(part)
    print("init: схема gis_pipeline применена")
    return 0


def cmd_simulate() -> int:
    print("simulate: заглушка, реализация на этапе разработки")
    return 0


def main(argv) -> int:
    if len(argv) < 2:
        print("Использование: python -m app.main <init|ingest|simulate|report|export1c>")
        return 1
    cmd = argv[1]
    if cmd == "init":
        return cmd_init()
    if cmd == "simulate":
        return cmd_simulate()
    print(f"Команда '{cmd}' пока не реализована")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))