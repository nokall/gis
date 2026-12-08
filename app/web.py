"""Flask interface to the LAS pipeline."""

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
ALL = "__all__"


def _selection(params):
    code = params.get("well")
    return code.strip().upper() if code and code != ALL else None


@app.get("/")
def index():
    files = sorted(path.name for path in RAW.glob("*.las") if path.is_file())
    well = _selection(request.args)
    wells = []
    anomalies = []
    try:
        with db.connection(retries=1) as conn:
            cur = conn.cursor(as_dict=True)
            wells = storage.summary(cur)
            if well is not None and well not in {row["code"] for row in wells}:
                flash(f"Скважина {well} не найдена.", "error")
                well = None
            anomalies = storage.fetch_anomalies(cur, well, limit=200)
    except Exception:
        app.logger.exception("Could not read well data")
        flash("Не удалось получить данные из SQL Server.", "error")
    return render_template(
        "index.html", files=files, wells=wells, well=well, anomalies=anomalies, kinds=KIND_RU,
    )


@app.post("/process")
def process():
    well = _selection(request.form)
    action = request.form.get("action")
    force = request.form.get("force") == "1"
    try:
        if action in {"ingest", "run"}:
            name = request.form.get("filename")
            available = {path.name: path for path in RAW.glob("*.las") if path.is_file()}
            if name not in available:
                raise ValueError("Выберите LAS-файл из списка")
            stats = ingest_las(available[name])
            if stats["skipped"]:
                flash(f"Файл {name} уже загружен.", "warning")
            else:
                flash(
                    f"{stats['well']}: принято {stats['accepted']}, отклонено {stats['rejected']}, "
                    f"пропусков {stats['missing']}, сдвиг {stats['shift_m']:+.3f} м.",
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
            flash("Отчёты сохранены в exchange/out.", "success")
        else:
            raise ValueError("Неизвестная операция")
    except ValueError as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Pipeline action failed")
        flash("Не удалось выполнить операцию. Проверьте подключение к SQL Server.", "error")
    return redirect(url_for("index", well=well))


@app.get("/download/anomalies")
def download_anomalies():
    well = _selection(request.args)
    try:
        with db.connection(retries=1) as conn:
            rows = storage.fetch_anomalies(conn.cursor(as_dict=True), well)
        return send_file(
            BytesIO(anomaly_csv(rows)), mimetype="text/csv", as_attachment=True,
            download_name=f"anomalies{export_suffix(well)}.csv",
        )
    except ValueError as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Could not export anomalies")
        flash("Не удалось получить данные из SQL Server.", "error")
    return redirect(url_for("index", well=well))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
