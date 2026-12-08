-- Replace w_A10 with the registered schema of the required well.
SELECT a.curve, a.kind, a.depth_from, a.depth_to, a.score, a.detail, r.source_file
FROM [w_A10].anomaly AS a JOIN dbo.run AS r ON r.id = a.run_id
ORDER BY a.depth_from, a.curve;
