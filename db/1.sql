SELECT
    w.code,
    r.source_file,
    COUNT(s.id)   AS sample_count,
    COUNT(rej.id) AS rejected_count,
    COUNT(a.id)   AS anomaly_count
FROM dbo.well w
LEFT JOIN dbo.run r        ON r.well_id = w.id
LEFT JOIN dbo.sample s     ON s.run_id = r.id
LEFT JOIN dbo.rejected rej ON rej.run_id = r.id
LEFT JOIN dbo.anomaly a    ON a.run_id = r.id
GROUP BY w.code, r.source_file
ORDER BY w.code, r.source_file;