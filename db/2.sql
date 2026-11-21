SELECT
    w.code,
    a.curve,
    a.kind,
    COUNT(*)          AS cnt,
    MIN(a.depth_from) AS first_depth,
    MAX(a.depth_to)   AS last_depth
FROM dbo.anomaly a
JOIN dbo.run r  ON r.id = a.run_id
JOIN dbo.well w ON w.id = r.well_id
WHERE a.detected_at >= DATEADD(DAY, -7, SYSDATETIME())
GROUP BY w.code, a.curve, a.kind
ORDER BY w.code, a.curve, a.kind;