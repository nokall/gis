from unittest.mock import Mock

import pytest

from app import db
from app.detect import rebuild_grid
from app.storage import check_schema, make_schema_name, schema_sql, view_sql


@pytest.mark.boundary
def test_schema_names_and_collisions():
    assert make_schema_name("A10") == "w_A10"
    assert make_schema_name("Nursery-1") == "w_Nursery_1"
    assert make_schema_name("\u0441\u043a\u0432\u0430\u0436\u0438\u043d\u0430") == "w_well"
    assert make_schema_name("A10 / West.2") == "w_A10_West_2"
    assert make_schema_name("A10", ["w_a10", "w_a10_2"]) == "w_A10_3"
    long = make_schema_name("a" * 200)
    assert len(long) == len(make_schema_name("a" * 200, [long])) == 100
    assert check_schema(long) == long


@pytest.mark.edge
def test_ddl_validates_names_and_handles_empty_registry():
    assert "[w_A10].sample" in schema_sql("w_A10")
    assert "WHERE 1=0" in view_sql([])
    assert "UNION ALL" in view_sql(["w_A10", "w_A20"])
    for ddl in (check_schema, schema_sql, lambda name: view_sql([name])):
        with pytest.raises(ValueError):
            ddl("w_A10] invalid")


@pytest.mark.edge
def test_transaction_commits_or_rolls_back(monkeypatch):
    conn = Mock()
    monkeypatch.setattr(db, "get_connection", Mock(return_value=conn))
    with db.transaction() as active:
        assert active is conn
    conn.commit.assert_called_once()
    conn.close.assert_called_once()
    conn.rollback.assert_not_called()
    conn.reset_mock()
    with pytest.raises(RuntimeError, match="insert failed"):
        with db.transaction():
            raise RuntimeError("insert failed")
    conn.rollback.assert_called_once()
    conn.close.assert_called_once()
    conn.commit.assert_not_called()


@pytest.mark.edge
def test_rebuild_grid_restores_leading_trailing_and_interior_gaps():
    rows = [
        {"curve": "GR", "depth_m": 1.0, "value": 2.0},
        {"curve": "RES", "depth_m": 1.5, "value": 3.0},
        {"curve": "GR", "depth_m": 2.0, "value": 4.0},
    ]
    grid, curves = rebuild_grid(rows, 0.5, 0.5, 5)
    assert grid == [0.5, 1, 1.5, 2, 2.5]
    assert curves == {"GR": [None, 2, None, 4, None], "RES": [None, None, 3, None, None]}


@pytest.mark.edge
def test_init_retries_sql_server_recovery_only(monkeypatch):
    from pymssql import OperationalError
    from app import main

    cursor = Mock()
    monkeypatch.setattr(main.time, "sleep", Mock())
    cursor.execute.side_effect = [OperationalError(904, b"starting"), None]
    main._execute_init_batch(cursor, "USE gis_pipeline")
    assert cursor.execute.call_count == 2

    cursor.reset_mock()
    cursor.execute.side_effect = OperationalError(50001, b"old schema")
    with pytest.raises(OperationalError):
        main._execute_init_batch(cursor, "USE gis_pipeline")
    cursor.execute.assert_called_once()



@pytest.mark.edge
def test_existing_anomaly_details_are_localized_for_display_and_export(monkeypatch):
    from app import storage
    from app.anomalies import DETAIL_RU
    from app.exchange import anomaly_csv

    monkeypatch.setattr(storage, "_anomaly_union", lambda cur, code: "SELECT 1")
    cursor = Mock()
    cursor.fetchall.return_value = [
        {"kind": "spike", "detected_at": None, "details": text}
        for text in [*DETAIL_RU, "Комментарий геофизика", None]
    ]
    rows = storage.fetch_anomalies(cursor)
    assert [row["details"] for row in rows] == [*DETAIL_RU.values(), "Комментарий геофизика", None]
    csv_text = anomaly_csv(rows).decode("utf-8-sig")
    for original, translation in DETAIL_RU.items():
        assert translation in csv_text
        assert original not in csv_text
