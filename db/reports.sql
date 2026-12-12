-- Отчётные запросы для SQL Server (раздел 4.4 пояснительной записки).
USE [gis_pipeline];
GO

-- 1. Замеры по скважинам, качество данных и сопоставление по глубине.
SELECT w.code AS well, r.source_file, r.uploaded_at, r.step_m, r.units,
       r.shift_m, r.shift_corr, r.ref_curve, r.n_rows, r.n_missing,
       r.n_dup_depth, r.analyzed_at
FROM dbo.run AS r
JOIN dbo.well AS w ON w.id = r.well_id
ORDER BY w.code, r.uploaded_at, r.id;

-- 2. Число аномалий по скважинам и видам за последние семь дней по UTC.
SELECT well, kind, COUNT_BIG(*) AS anomalies
FROM dbo.v_anomaly_all
WHERE detected_at >= DATEADD(day, -7, SYSUTCDATETIME())
GROUP BY well, kind
ORDER BY well, kind;

-- 3. Интервалы аномалий выбранной скважины. Подставьте её код.
DECLARE @well nvarchar(64) = N'DEMO-CALIPER';

SELECT well, curve, kind, depth_from, depth_to, score, details, source_file
FROM dbo.v_anomaly_all
WHERE well = @well
ORDER BY depth_from, curve, depth_to, kind, source_file;
