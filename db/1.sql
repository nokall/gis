SELECT w.code, r.source_file, r.uploaded_at, r.step_m, r.units,
       r.shift_m, r.shift_corr, r.ref_curve, r.n_rows, r.n_missing, r.n_dup_depth, r.analyzed_at
FROM dbo.run AS r JOIN dbo.well AS w ON w.id = r.well_id
ORDER BY w.code, r.uploaded_at, r.id;
