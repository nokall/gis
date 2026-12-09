"""Parameterized SQL Server operations for the well registry and well schemas."""

from __future__ import annotations

import re
from itertools import islice

from app.anomalies import DETAIL_RU


_SCHEMA = re.compile(r"w_[A-Za-z0-9_]{1,100}")


def make_schema_name(code, taken=()):
    stem = "w_" + (re.sub(r"[^A-Za-z0-9]+", "_", code).strip("_") or "well")
    names = {name.casefold() for name in taken}
    name = stem[:100]
    index = 2
    while name.casefold() in names:
        suffix = f"_{index}"
        name = stem[:100 - len(suffix)] + suffix
        index += 1
    return name


def check_schema(name):
    if not isinstance(name, str) or not _SCHEMA.fullmatch(name):
        raise ValueError(f"Недопустимое имя схемы скважины: {name!r}.")
    return name


def lock_registry(cur):
    # Keep well registration, schema allocation and concurrent reanalysis consistent.
    cur.execute("""
        DECLARE @result int;
        EXEC @result = sys.sp_getapplock @Resource = N'gis_pipeline_registry',
            @LockMode = N'Exclusive', @LockOwner = N'Transaction', @LockTimeout = 30000;
        IF @result < 0 THROW 50002, 'Не удалось заблокировать реестр скважин.', 1;
    """)


def list_wells(cur):
    cur.execute("SELECT id, code, schema_name FROM dbo.well ORDER BY code")
    return cur.fetchall()


def select_wells(cur, code=None):
    wells = list_wells(cur)
    if code is None:
        return wells
    found = [well for well in wells if well["code"].upper() == code.strip().upper()]
    if not found:
        available = ", ".join(well["code"] for well in wells) or "?"
        raise ValueError(f"Скважина {code!r} не найдена. Доступные скважины: {available}.")
    return found


def get_or_create_well(cur, code, unit):
    code = code.strip().upper()
    cur.execute("SELECT id, code, schema_name FROM dbo.well WHERE code = %s", (code,))
    well = cur.fetchone()
    if well is None:
        cur.execute("""
            INSERT INTO dbo.well (code, name, unit)
            OUTPUT INSERTED.id, INSERTED.code, INSERTED.schema_name
            VALUES (%s, %s, %s)
        """, (code, code, unit))
        well = cur.fetchone()
    return well


def schema_sql(name):
    name = check_schema(name)
    return f"""
        IF SCHEMA_ID(N'{name}') IS NULL EXEC(N'CREATE SCHEMA [{name}]');
        IF OBJECT_ID(N'[{name}].sample', N'U') IS NULL
        CREATE TABLE [{name}].sample (
            id BIGINT IDENTITY PRIMARY KEY,
            run_id INT NOT NULL REFERENCES dbo.run(id),
            curve NVARCHAR(32) NOT NULL,
            depth_m FLOAT NOT NULL,
            value FLOAT NOT NULL,
            UNIQUE (run_id, curve, depth_m)
        );
        IF OBJECT_ID(N'[{name}].rejected', N'U') IS NULL
        CREATE TABLE [{name}].rejected (
            id BIGINT IDENTITY PRIMARY KEY,
            run_id INT NOT NULL REFERENCES dbo.run(id),
            curve NVARCHAR(32) NULL,
            depth_m FLOAT NULL,
            code NVARCHAR(16) NOT NULL,
            reason NVARCHAR(256) NOT NULL
        );
        IF OBJECT_ID(N'[{name}].anomaly', N'U') IS NULL
        CREATE TABLE [{name}].anomaly (
            id BIGINT IDENTITY PRIMARY KEY,
            run_id INT NOT NULL REFERENCES dbo.run(id),
            curve NVARCHAR(64) NOT NULL,
            kind NVARCHAR(16) NOT NULL,
            depth_from FLOAT NOT NULL,
            depth_to FLOAT NOT NULL,
            score FLOAT NULL,
            n_points INT NULL,
            detail NVARCHAR(256) NULL,
            detected_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
        );
    """


def ensure_schema(cur, well):
    name = well["schema_name"]
    if name is None:
        taken = [item["schema_name"] for item in list_wells(cur) if item["schema_name"]]
        name = make_schema_name(well["code"], taken)
    cur.execute(schema_sql(name))
    if well["schema_name"] is None:
        cur.execute("UPDATE dbo.well SET schema_name = %s WHERE id = %s", (name, well["id"]))
    return name


def find_run(cur, well_id, source_file):
    cur.execute("SELECT id FROM dbo.run WHERE well_id = %s AND source_file = %s", (well_id, source_file))
    return cur.fetchone()


def get_reference_run(cur, well_id):
    cur.execute("""
        SELECT TOP (1) id FROM dbo.run WHERE well_id = %s ORDER BY uploaded_at, id
    """, (well_id,))
    return cur.fetchone()


def create_run(cur, well_id, run, ref_run_id):
    cur.execute("""
        INSERT INTO dbo.run (
            well_id, source_file, uploaded_at, step_m, units, shift_m, shift_corr,
            ref_run_id, ref_curve, n_rows, n_missing, n_dup_depth, grid_start_m, grid_points,
            n_accepted, n_rejected, n_reconstructed
        )
        OUTPUT INSERTED.id
        VALUES (%s, %s, SYSUTCDATETIME(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        well_id, run.source_file, run.grid_step_m, run.depth_unit,
        run.shift_m, run.shift_corr, ref_run_id, run.ref_curve, run.stats["rows_total"],
        run.stats["missing"], run.stats["depth_dups"], run.grid[0] if run.grid else None, len(run.grid),
        run.stats['accepted'], run.stats['rejected'], run.stats['reconstructed'],
    ))
    return cur.fetchone()["id"]


def _insert_chunks(cur, statement, rows):
    prefix, _, template = statement.partition("VALUES")
    template = template.strip()
    iterator = iter(rows)
    while chunk := list(islice(iterator, 500)):
        placeholders = ", ".join([template] * len(chunk))
        params = tuple(value for row in chunk for value in row)
        cur.execute(f"{prefix}VALUES {placeholders}", params)


def save_run_data(cur, schema, run_id, run):
    name = check_schema(schema)
    _insert_chunks(cur, f"INSERT INTO [{name}].sample (run_id, curve, depth_m, value) VALUES (%s, %s, %s, %s)", (
        (run_id, curve, depth, value)
        for curve, values in run.curves.items()
        for depth, value in zip(run.grid, values) if value is not None
    ))
    _insert_chunks(cur, f"""
        INSERT INTO [{name}].rejected (run_id, curve, depth_m, code, reason)
        VALUES (%s, %s, %s, %s, %s)
    """, ((run_id, row.curve, row.depth_m, row.code, row.reason) for row in run.rejections))


def load_series(cur, schema, run_id, curve):
    name = check_schema(schema)
    cur.execute(f"""
        SELECT depth_m, value FROM [{name}].sample
        WHERE run_id = %s AND curve = %s ORDER BY depth_m
    """, (run_id, curve))
    rows = cur.fetchall()
    if not rows:
        return None
    return [row["depth_m"] for row in rows], [row["value"] for row in rows]


def load_run_curves(cur, schema, run_id):
    name = check_schema(schema)
    cur.execute(f"""
        SELECT curve, depth_m, value FROM [{name}].sample WHERE run_id = %s ORDER BY depth_m, curve
    """, (run_id,))
    return cur.fetchall()


def runs_for_detection(cur, code=None, force=False):
    runs = []
    for well in select_wells(cur, code):
        if not well["schema_name"]:
            continue
        cur.execute("""
            SELECT id, step_m, grid_start_m, grid_points FROM dbo.run
            WHERE well_id = %s AND (%s = 1 OR analyzed_at IS NULL)
            ORDER BY uploaded_at, id
        """, (well["id"], int(force)))
        runs.extend(dict(run, code=well["code"], schema_name=well["schema_name"]) for run in cur.fetchall())
    return runs


def save_anomalies(cur, schema, run_id, anomalies):
    name = check_schema(schema)
    cur.execute(f"DELETE FROM [{name}].anomaly WHERE run_id = %s", (run_id,))
    _insert_chunks(cur, f"""
        INSERT INTO [{name}].anomaly
            (run_id, curve, kind, depth_from, depth_to, score, n_points, detail)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        (run_id, item.curve, item.kind, item.depth_from, item.depth_to, item.score, item.n_points, item.detail)
        for item in anomalies
    ))
    cur.execute("UPDATE dbo.run SET analyzed_at = SYSUTCDATETIME() WHERE id = %s", (run_id,))


def _anomaly_select(name):
    name = check_schema(name)
    return f"""
        SELECT w.code AS well, a.curve, a.depth_from, a.depth_to, a.kind, a.detected_at,
               a.score, a.n_points, a.detail AS details, r.source_file
        FROM [{name}].anomaly a
        JOIN dbo.run r ON r.id = a.run_id
        JOIN dbo.well w ON w.id = r.well_id
    """


def view_sql(schemas):
    selects = [_anomaly_select(name) for name in schemas]
    body = " UNION ALL ".join(selects) if selects else """
        SELECT CAST(NULL AS NVARCHAR(64)) AS well, CAST(NULL AS NVARCHAR(64)) AS curve,
               CAST(NULL AS FLOAT) AS depth_from, CAST(NULL AS FLOAT) AS depth_to,
               CAST(NULL AS NVARCHAR(16)) AS kind, CAST(NULL AS DATETIME2) AS detected_at,
               CAST(NULL AS FLOAT) AS score, CAST(NULL AS INT) AS n_points,
               CAST(NULL AS NVARCHAR(256)) AS details, CAST(NULL AS NVARCHAR(256)) AS source_file
        WHERE 1=0
    """
    definition = "CREATE OR ALTER VIEW dbo.v_anomaly_all AS " + body
    return "EXEC(N'" + definition.replace("'", "''") + "')"


def rebuild_views(cur):
    cur.execute(view_sql(well["schema_name"] for well in list_wells(cur) if well["schema_name"]))


def _anomaly_union(cur, code):
    return " UNION ALL ".join(
        _anomaly_select(well["schema_name"])
        for well in select_wells(cur, code) if well["schema_name"]
    )


def anomaly_options(cur, code=None):
    body = _anomaly_union(cur, code)
    if not body:
        return [], []
    cur.execute(f"SELECT DISTINCT curve, source_file FROM ({body}) AS anomalies")
    rows = cur.fetchall()
    return sorted({r["curve"] for r in rows}), sorted({r["source_file"] for r in rows})


def fetch_anomalies(cur, code=None, limit=None, *, kind=None, curve=None,
                    source_file=None, min_depth=None, max_depth=None):
    body = _anomaly_union(cur, code)
    if not body:
        return []
    top = "TOP (%s)" if limit is not None else ""
    params = [limit] if limit is not None else []
    clauses = []
    for predicate, value in (
        ("kind = %s", kind), ("curve = %s", curve), ("source_file = %s", source_file),
        ("depth_to >= %s", min_depth), ("depth_from <= %s", max_depth),
    ):
        if value is not None:
            clauses.append(predicate)
            params.append(value)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    cur.execute(f"""
        SELECT {top} * FROM ({body}) AS anomalies
        {where}
        ORDER BY well, depth_from, depth_to, curve, kind, source_file
    """, tuple(params) or None)
    rows = cur.fetchall()
    for row in rows:
        row["details"] = DETAIL_RU.get(row["details"], row["details"])
    return rows


def summary(cur, code=None):
    result = []
    for well in select_wells(cur, code):
        cur.execute("""
            SELECT COUNT(*) AS runs, COALESCE(SUM(CAST(n_missing AS BIGINT)), 0) AS missing,
                CASE WHEN COUNT(*) = COUNT(n_accepted) THEN COALESCE(SUM(n_accepted), 0) END AS accepted,
                CASE WHEN COUNT(*) = COUNT(n_rejected) THEN COALESCE(SUM(n_rejected), 0) END AS rejected,
                CASE WHEN COUNT(*) = COUNT(n_reconstructed) THEN COALESCE(SUM(n_reconstructed), 0) END AS reconstructed,
                (SELECT TOP (1) shift_m FROM dbo.run WHERE well_id = %s
                    ORDER BY uploaded_at DESC, id DESC) AS last_shift_m
            FROM dbo.run WHERE well_id = %s
        """, (well["id"], well["id"]))
        counts = cur.fetchone()
        name = well["schema_name"]
        anomalies = 0
        if name:
            cur.execute(f"SELECT COUNT_BIG(*) AS anomalies FROM [{check_schema(name)}].anomaly")
            anomalies = cur.fetchone()["anomalies"]
        accepted = counts["accepted"]
        total = accepted + counts["rejected"] + counts["missing"] if accepted is not None else 0
        result.append(dict(
            code=well["code"], schema=name, **counts, anomalies=anomalies,
            quality_ratio=accepted / total if total else None,
        ))
    return result


def reset_database(cur):
    cur.execute("DROP VIEW IF EXISTS dbo.v_anomaly_all")
    cur.execute("SELECT name FROM sys.schemas")
    names = [row["name"] for row in cur.fetchall() if _SCHEMA.fullmatch(row["name"])]
    for name in names:
        name = check_schema(name)
        cur.execute(f"""
            DROP TABLE IF EXISTS [{name}].anomaly, [{name}].rejected, [{name}].sample;
            DROP SCHEMA IF EXISTS [{name}];
        """)
    cur.execute("""
        DROP TABLE IF EXISTS dbo.anomaly, dbo.rejected, dbo.sample;
        DROP TABLE IF EXISTS dbo.run;
        DROP TABLE IF EXISTS dbo.well;
    """)
    return len(names)
