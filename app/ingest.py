"""Load an aligned LAS run in a single transaction."""

from pathlib import Path

from app import db, storage
from app.las_reader import read_las
from app.pipeline import PipelineError, process_las
from app.validate import read_limits

DEFAULT_LIMITS = Path(__file__).resolve().parents[1] / "config/reference/limits.csv"


def ingest_las(path, limits_path=None, max_shift_m=5.0, min_corr=0.5):
    las = read_las(path)
    limits = read_limits(limits_path or DEFAULT_LIMITS)
    code = (las.well.get("WELL") or las.well.get("UWI") or "").strip().upper()
    if not code:
        raise PipelineError("В LAS отсутствуют WELL и UWI")
    source = Path(path).name
    with db.transaction() as conn:
        cur = conn.cursor(as_dict=True)
        storage.lock_registry(cur)
        well = storage.get_or_create_well(cur, code, las.depth_unit)
        existing = storage.find_run(cur, well["id"], source)
        if existing:
            return dict(
                skipped=1, well=code, file=source, run_id=existing["id"], schema=well["schema_name"],
                accepted=0, rejected=0, missing=0, depth_dups=0, shift_m=None,
                shift_corr=None, ref_curve=None, ref_run=None, warnings=[],
            )

        reference = storage.get_reference_run(cur, well["id"])
        ref_id = reference["id"] if reference else None
        loader = None
        if reference and well["schema_name"]:
            def loader(curve):
                return storage.load_series(cur, well["schema_name"], ref_id, curve)

        run = process_las(las, limits, source, loader, max_shift_m=max_shift_m, min_corr=min_corr)
        schema = storage.ensure_schema(cur, well)
        run_id = storage.create_run(cur, well["id"], run, ref_id)
        storage.save_run_data(cur, schema, run_id, run)

    try:
        with db.transaction() as conn:
            cur = conn.cursor(as_dict=True)
            storage.lock_registry(cur)
            storage.rebuild_views(cur)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Ошибка обновления представления dbo.v_anomaly_all")
        warning = "Замер сохранён, но обновить общее представление аномалий не удалось."
        run.warnings.append(warning)
        print(f"Предупреждение: {warning}")

    return dict(
        skipped=0, well=code, file=source, run_id=run_id, schema=schema,
        **{key: run.stats[key] for key in ("accepted", "rejected", "missing", "depth_dups", "reconstructed")},
        shift_m=run.shift_m, shift_corr=run.shift_corr, ref_curve=run.ref_curve,
        ref_run=ref_id, warnings=run.warnings,
    )
