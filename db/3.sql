SELECT
    w.code,
    COUNT(s.id)   AS accepted,
    COUNT(rej.id) AS rejected,
    CAST(COUNT(s.id) AS FLOAT)
        / NULLIF(COUNT(s.id) + COUNT(rej.id), 0) AS quality_ratio
FROM dbo.well w
LEFT JOIN dbo.run r        ON r.well_id = w.id
LEFT JOIN dbo.sample s     ON s.run_id = r.id
LEFT JOIN dbo.rejected rej ON rej.run_id = r.id
GROUP BY w.code
ORDER BY w.code;