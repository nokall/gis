SELECT COUNT(*) AS wells FROM dbo.well;
SELECT COUNT(*) AS runs FROM dbo.run;
SELECT COUNT(*) AS anomalies FROM dbo.v_anomaly_all;
SELECT code, schema_name FROM dbo.well ORDER BY code;
