import csv
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import Mock

import pytest

from app import exchange, web
from app.anomalies import KIND_RU
from app.main import main


A10 = dict(
    code="A10", schema="w_A10", accepted=5, rejected=1, missing=2, anomalies=1,
    quality_ratio=5 / 6, runs=1, last_shift_m=1.5,
)
NURSERY = dict(A10, code="NURSERY-1", schema="w_NURSERY_1", anomalies=0)
SPIKE = dict(
    well="A10", curve="GR", depth_from=1000.5, depth_to=1000.5, kind="spike",
    detected_at=datetime(2024, 10, 9), score=9.0, n_points=1, details="Hampel",
    source_file="A10_sim.las",
)


@pytest.fixture
def fake_storage(monkeypatch):
    @contextmanager
    def connection(**options):
        yield Mock()

    monkeypatch.setattr(exchange.db, "connection", connection)
    monkeypatch.setattr(exchange.storage, "summary", lambda cur, code=None: [
        row for row in (A10, NURSERY) if code is None or row["code"] == code
    ])
    fetch = Mock(side_effect=lambda cur, code=None, limit=None: [SPIKE] if code in (None, "A10") else [])
    monkeypatch.setattr(exchange.storage, "fetch_anomalies", fetch)
    return fetch


@pytest.mark.boundary
def test_csv_encoding_columns_filter_and_empty_file(tmp_path, fake_storage):
    summary, anomalies = exchange.export_to_1c("A10", tmp_path)
    assert summary.name == "well_summary_A10.csv"
    assert anomalies.name == "anomalies_A10.csv"
    assert summary.read_bytes().startswith(b"\xef\xbb\xbfcode;accepted;")
    assert anomalies.read_bytes().startswith(b"\xef\xbb\xbfwell;curve;")
    with anomalies.open(encoding="utf-8-sig", newline="") as stream:
        row, = csv.DictReader(stream, delimiter=";")
    assert row["well"] == "A10"
    assert row["kind"] == KIND_RU["spike"]
    assert row["kind_code"] == "spike"
    assert row["depth_from"] == "1000.5"
    assert row["detected_at"] == "2024-10-09"
    _, empty = exchange.export_to_1c("NURSERY-1", tmp_path)
    assert len(empty.read_text(encoding="utf-8-sig").splitlines()) == 1
    all_summary, all_anomalies = exchange.export_to_1c(out_dir=tmp_path)
    assert (all_summary.name, all_anomalies.name) == ("well_summary.csv", "anomalies.csv")
    assert "NURSERY-1" in all_summary.read_text(encoding="utf-8-sig")


@pytest.mark.edge
def test_safe_file_suffix_and_reset_confirmation(capsys):
    assert exchange.safe_name("A10.. /W-1") == "A10____W-1"
    assert main(["reset"]) == 1
    assert "--yes" in capsys.readouterr().err


@pytest.mark.edge
def test_web_filters_detection_and_download(monkeypatch, fake_storage):
    detect = Mock(return_value={"A10": 1})
    monkeypatch.setattr(web, "detect_and_save_anomalies", detect)
    client = web.app.test_client()
    response = client.get("/?well=A10")
    assert response.status_code == 200
    assert KIND_RU["spike"] in response.get_data(as_text=True)
    fake_storage.assert_called_with(fake_storage.call_args.args[0], "A10", limit=200)
    response = client.post("/process", data={"action": "detect", "well": "A10", "force": "1"})
    assert response.status_code == 302
    detect.assert_called_once_with("A10", True)
    response = client.get("/download/anomalies?well=A10")
    assert response.status_code == 200
    assert "anomalies_A10.csv" in response.headers["Content-Disposition"]
    assert response.data.startswith(b"\xef\xbb\xbf")
