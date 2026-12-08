SELECT well, kind, COUNT_BIG(*) AS anomalies
FROM dbo.v_anomaly_all
WHERE detected_at >= DATEADD(day, -7, SYSUTCDATETIME())
GROUP BY well, kind
ORDER BY well, kind;
