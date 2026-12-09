"""Command-line entry point for the GIS pipeline."""

import argparse
import re
import sys
import time
from pathlib import Path

RAW = Path("data/raw")


def _execute_init_batch(cur, sql):
    from pymssql import OperationalError

    # master can already accept queries while the project database is recovering.
    for attempt in range(30):
        try:
            cur.execute(sql)
            return
        except OperationalError as error:
            if error.args[:1] != (904,) or attempt == 29:
                raise
            time.sleep(1)


def cmd_init():
    from app import db, storage

    script = Path("db/init.sql").read_text(encoding="utf-8")
    parts = re.split(r"^\s*GO\s*$", script, flags=re.MULTILINE | re.IGNORECASE)
    with db.connection(database="master") as conn:
        cur = conn.cursor()
        for part in parts:
            if part.strip():
                _execute_init_batch(cur, part.strip())
    with db.transaction() as conn:
        cur = conn.cursor(as_dict=True)
        storage.lock_registry(cur)
        storage.rebuild_views(cur)
    print("Схема базы применена.")
    return 0


def cmd_reset(confirmed):
    if not confirmed:
        print("Для удаления данных укажите reset --yes", file=sys.stderr)
        return 1
    from app import db, storage

    with db.connection(database="master") as conn:
        cur = conn.cursor()
        from app.config import DB_NAME
        cur.execute("SELECT DB_ID(%s)", (DB_NAME,))
        if cur.fetchone()[0] is None:
            print("База ещё не создана.")
            return 0
    with db.transaction() as conn:
        cur = conn.cursor(as_dict=True)
        storage.lock_registry(cur)
        count = storage.reset_database(cur)
    print(f"Удалено схем скважин: {count}. Выполните init.")
    return 0


def _raw_files():
    return sorted(path for path in RAW.glob("*.las") if "_sim" not in path.stem.lower())


def cmd_simulate(args):
    from app.simulate import make_second_run, make_synthetic_well

    sources = [args.src] if args.src else _raw_files()
    if not sources:
        sources = [make_synthetic_well(RAW / "SIM-1.las")]
        print(f"Создан исходный замер {sources[0]}")
    for source in sources:
        output = RAW / f"{source.stem}_sim.las"
        truth = make_second_run(source, output, args.shift, args.noise, args.seed, not args.no_defects)
        print(f"{output}, сдвиг {truth['shift_m']:+g} м, внедрено сбоев: {len(truth['defects'])}")
        if not truth["defects"] and not args.no_defects:
            print("Сбои не внедрены. Требуется не менее 150 строк и числовая кривая.")
    return 0


def cmd_ingest(path, run_detection=False):
    from app.ingest import ingest_las

    if path is None:
        files = _raw_files()
        if not files:
            raise ValueError(f"В {RAW} нет исходных LAS-файлов")
        path = files[0]
    stats = ingest_las(path)
    if stats["skipped"]:
        print(f"{stats['well']}: файл {stats['file']} уже загружен, пропущен")
    else:
        print(
            f"{stats['well']}: принято {stats['accepted']}, отклонено {stats['rejected']}, "
            f"пропусков {stats['missing']}, восстановлено на сетке {stats['reconstructed']}, сдвиг {stats['shift_m']:+.3f} м"
        )
        for warning in stats["warnings"]:
            print(f"Предупреждение: {warning}")
    return cmd_detect(stats["well"], False) if run_detection else 0


def cmd_detect(well, force):
    from app.detect import detect_and_save_anomalies

    counts = detect_and_save_anomalies(well, force)
    if not counts:
        print("Нет замеров для анализа.")
    for code, count in counts.items():
        print(f"{code}: найдено аномалий {count}")
    return 0


def cmd_report(well):
    from app.exchange import export_suffix
    from app.report import build_report, export_csv, print_report

    rows = build_report(well)
    print_report(rows)
    print(export_csv(rows, f"exchange/out/well_summary{export_suffix(well)}.csv"))
    return 0


def cmd_export(well):
    from app.exchange import export_to_1c

    from app.exchange import export_suffix
    summary, anomalies = export_to_1c(well)
    print(summary, anomalies, summary.parent / f"gis_snapshot{export_suffix(well)}.json", sep="\n")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Конвейер обработки данных ГИС")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("reset").add_argument("--yes", action="store_true")
    simulation = commands.add_parser("simulate")
    simulation.add_argument("--src", type=Path)
    simulation.add_argument("--shift", type=float, default=1.5)
    simulation.add_argument("--noise", type=float, default=0.02)
    simulation.add_argument("--seed", type=int, default=42)
    simulation.add_argument("--no-defects", action="store_true")
    for name in ("run", "ingest"):
        commands.add_parser(name).add_argument("file", type=Path, nargs="?")
    detection = commands.add_parser("detect")
    detection.add_argument("--well")
    detection.add_argument("--force", action="store_true")
    for name in ("report", "export1c"):
        commands.add_parser(name).add_argument("--well")

    args = parser.parse_args(argv)
    actions = {
        "init": lambda: cmd_init(),
        "reset": lambda: cmd_reset(args.yes),
        "simulate": lambda: cmd_simulate(args),
        "run": lambda: cmd_ingest(args.file, True),
        "ingest": lambda: cmd_ingest(args.file),
        "detect": lambda: cmd_detect(args.well, args.force),
        "report": lambda: cmd_report(args.well),
        "export1c": lambda: cmd_export(args.well),
    }
    try:
        return actions[args.command]()
    except (ValueError, FileNotFoundError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
