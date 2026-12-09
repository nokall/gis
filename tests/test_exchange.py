import csv
import json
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
    monkeypatch.setattr(exchange.db, "transaction", connection)
    monkeypatch.setattr(exchange.storage, "summary", lambda cur, code=None: [
        row for row in (A10, NURSERY) if code is None or row["code"] == code
    ])
    monkeypatch.setattr(exchange.storage, "list_wells", lambda cur: [A10, NURSERY])
    monkeypatch.setattr(exchange.storage, "anomaly_options", lambda cur, code: (["GR"], ["A10_sim.las"]))
    fetch = Mock(side_effect=lambda cur, code=None, limit=None, **filters: [SPIKE] if code in (None, "A10") else [])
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
    snapshot = json.loads((tmp_path / "gis_snapshot_NURSERY-1.json").read_text(encoding="utf-8"))
    assert snapshot["scope"] == "NURSERY-1" and snapshot["intervals"] == []
    assert [row["code"] for row in snapshot["wells"]] == ["NURSERY-1"]
    assert len(empty.read_text(encoding="utf-8-sig").splitlines()) == 1
    all_summary, all_anomalies = exchange.export_to_1c(out_dir=tmp_path)
    assert (all_summary.name, all_anomalies.name) == ("well_summary.csv", "anomalies.csv")
    full = json.loads((tmp_path / "gis_snapshot.json").read_text(encoding="utf-8"))
    assert full["scope"] is None and full["intervals"][0]["kind"] == KIND_RU["spike"]
    assert full["intervals"][0]["detected_at"] == "2024-10-09"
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
    response = client.get("/?well=A10", follow_redirects=True)
    assert response.status_code == 200
    assert KIND_RU["spike"] in response.get_data(as_text=True)
    fake_storage.assert_called_with(fake_storage.call_args.args[0], "A10")
    response = client.post("/process", data={"action": "detect", "well": "A10", "force": "1"})
    assert response.status_code == 302
    detect.assert_called_once_with("A10", True)
    response = client.get("/download/anomalies?well=A10")
    assert response.status_code == 200
    assert "anomalies_A10.csv" in response.headers["Content-Disposition"]
    assert response.data.startswith(b"\xef\xbb\xbf")


@pytest.mark.boundary
def test_complete_well_list_and_separate_catalog(fake_storage):
    rows = [dict(SPIKE, depth_from=i, depth_to=i) for i in range(251)]
    fake_storage.side_effect = lambda cur, code=None: rows if code == "A10" else rows + [dict(SPIKE, well="NURSERY-1")]
    client = web.app.test_client()
    home = client.get("/").get_data(as_text=True)
    fake_storage.assert_not_called()
    assert "Все аномалии" in home
    well_page = client.get("/anomalies?well=A10").get_data(as_text=True)
    assert "Найдено записей: 251" in well_page
    assert "<td>250.000</td>" in well_page
    all_page = client.get("/anomalies").get_data(as_text=True)
    assert "Найдено записей: 252" in all_page


@pytest.mark.edge
def test_web_filters_are_shared_by_catalog_and_download(fake_storage):
    args = dict(well="A10", kind="spike", curve="GR", source_file="A10_sim.las",
                min_depth="1000,25", max_depth="1001")
    client = web.app.test_client()
    for path in ("/anomalies", "/download/anomalies"):
        response = client.get(path, query_string=args)
        assert response.status_code == 200
        assert fake_storage.call_args.args[1] == "A10"
        assert fake_storage.call_args.kwargs == dict(
            kind="spike", curve="GR", source_file="A10_sim.las", min_depth=1000.25, max_depth=1001.0,
        )
    for bad in ({"min_depth": "NaN"}, {"min_depth": "3", "max_depth": "2"}, {"kind": "unknown"}):
        assert client.get("/anomalies", query_string=bad).status_code == 400
