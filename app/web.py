"""Flask interface to the LAS pipeline."""

import math
from io import BytesIO
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, send_file, url_for

from app import config, db, storage
from app.anomalies import KIND_RU
from app.detect import detect_and_save_anomalies
from app.exchange import anomaly_csv, export_suffix, export_to_1c
from app.ingest import ingest_las

app = Flask(__name__)
app.secret_key = config.FLASK_SECRET_KEY
RAW = Path("data/raw")
DEMO = Path("data/demo")
ALL = "__all__"


def _selection(params):
    code = params.get("well")
    return code.strip().upper() if code and code != ALL else None


def _las_files():
    files = {path.name: path for path in RAW.glob("*.las") if path.is_file()}
    files.update({f"demo/{path.name}": path for path in DEMO.glob("*.las") if path.is_file()})
    return files


def _filters(params):
    filters = {}
    for key in ("kind", "curve", "source_file"):
        value = params.get(key)
        if value:
            filters[key] = value
    if "kind" in filters and filters["kind"] not in KIND_RU:
        raise ValueError("Неизвестный вид аномалии.")
    for key in ("min_depth", "max_depth"):
        raw = params.get(key, "").strip()
        if raw:
            try:
                value = float(raw.replace(",", "."))
                if not math.isfinite(value):
                    raise ValueError
            except ValueError:
                raise ValueError("Укажите конечное число для границы глубины.") from None
            filters[key] = value
    if filters.get("min_depth", -math.inf) > filters.get("max_depth", math.inf):
        raise ValueError("Начальная глубина должна быть меньше или равна конечной.")
    return filters


@app.get("/")
def index():
    if _selection(request.args):
        return redirect(url_for("anomaly_catalog", **request.args.to_dict()))
    wells = []
    status = 200
    try:
        with db.connection(retries=1) as conn:
            wells = storage.summary(conn.cursor(as_dict=True))
    except Exception:
        status = 503
        app.logger.exception("Could not read well data")
        flash("Не удалось получить данные из SQL Server.", "error")
    return render_template("index.html", files=sorted(_las_files()), wells=wells), status


@app.get("/anomalies")
def anomaly_catalog():
    well = _selection(request.args)
    wells, curves, sources, anomalies = [], [], [], []
    filters = {key: request.args[key] for key in ("kind", "curve", "source_file", "min_depth", "max_depth")
               if request.args.get(key)}
    status = 200
    try:
        with db.connection(retries=1) as conn:
            cur = conn.cursor(as_dict=True)
            wells = storage.list_wells(cur)
            curves, sources = storage.anomaly_options(cur, well)
            filters = _filters(request.args)
            anomalies = storage.fetch_anomalies(cur, well, **filters)
    except ValueError as exc:
        flash(str(exc), "error")
        status = 400
    except Exception:
        app.logger.exception("Could not read anomalies")
        flash("Не удалось получить аномалии из SQL Server.", "error")
        status = 503
    return render_template(
        "anomalies.html", wells=wells, well=well, anomalies=anomalies, kinds=KIND_RU,
        filters=filters, curves=curves, sources=sources, valid=status == 200,
    ), status


@app.get("/alignment/<well>")
def alignment(well):
    try:
        with db.connection(retries=1) as conn:
            cur = conn.cursor(as_dict=True)
            selected, = storage.select_wells(cur, well)
            cur.execute("""
                SELECT id, ref_run_id, ref_curve, shift_m, step_m, source_file
                FROM dbo.run WHERE well_id = %s AND ref_run_id IS NOT NULL AND ref_curve IS NOT NULL
                ORDER BY uploaded_at DESC, id DESC
            """, (selected["id"],))
            runs = cur.fetchall()
            run_id = request.args.get("run", type=int)
            run = next((r for r in runs if r["id"] == run_id), None) if run_id else next(iter(runs), None)
            chart = None
            if run:
                name = selected["schema_name"]
                curve = run["ref_curve"]
                reference = storage.load_series(cur, name, run["ref_run_id"], curve)
                target = storage.load_series(cur, name, run["id"], curve)
                if reference and target:
                    cur.execute("SELECT step_m FROM dbo.run WHERE id = %s", (run["ref_run_id"],))
                    ref_step = cur.fetchone()["step_m"]
                    anomalies = storage.fetch_anomalies(cur, well, source_file=run["source_file"])
                    from app.alignment_plot import alignment_chart
                    chart = alignment_chart(reference, target, ref_step, run, anomalies)
        return render_template("alignment.html", well=well, runs=runs, run=run, chart=chart)
    except ValueError as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Cannot read alignment")
        flash("Не удалось получить данные сопоставления из SQL Server.", "error")
    return redirect(url_for("index"))


@app.post("/process")
def process():
    well = _selection(request.form)
    action = request.form.get("action")
    force = request.form.get("force") == "1"
    try:
        if action in {"ingest", "run"}:
            name = request.form.get("filename")
            available = _las_files()
            if name not in available:
                raise ValueError("Выберите LAS-файл из списка")
            stats = ingest_las(available[name])
            if stats["skipped"]:
                flash(f"Файл {name} уже загружен.", "warning")
            else:
                flash(
                    f"{stats['well']}: принято {stats['accepted']}, отклонено {stats['rejected']}, "
                    f"пропусков {stats['missing']}, восстановлено на сетке {stats['reconstructed']}, сдвиг {stats['shift_m']:+.3f} м.",
                    "success",
                )
                for warning in stats["warnings"]:
                    flash(warning, "warning")
            if action == "run":
                well = stats["well"]
                counts = detect_and_save_anomalies(well, force)
                flash(f"Найдено аномалий: {sum(counts.values())}.", "success")
        elif action == "detect":
            counts = detect_and_save_anomalies(well, force)
            flash(f"Найдено аномалий: {sum(counts.values())}.", "success")
        elif action == "export":
            export_to_1c(well)
            flash(f"Выгрузка для регистров 1С: exchange/out/gis_snapshot{export_suffix(well)}.json. Также сохранены два CSV.", "success")
        else:
            raise ValueError("Неизвестная операция")
    except ValueError as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Pipeline action failed")
        flash("Не удалось выполнить операцию. Проверьте подключение к SQL Server.", "error")
    if action in {"run", "detect"}:
        return redirect(url_for("anomaly_catalog", well=well))
    return redirect(url_for("index"))


@app.get("/download/anomalies")
def download_anomalies():
    well = _selection(request.args)
    try:
        with db.connection(retries=1) as conn:
            rows = storage.fetch_anomalies(conn.cursor(as_dict=True), well, **_filters(request.args))
        return send_file(
            BytesIO(anomaly_csv(rows)), mimetype="text/csv", as_attachment=True,
            download_name=f"anomalies{export_suffix(well)}.csv",
        )
    except ValueError as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Could not export anomalies")
        flash("Не удалось получить данные из SQL Server.", "error")
    return redirect(url_for("anomaly_catalog", **request.args.to_dict()))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
