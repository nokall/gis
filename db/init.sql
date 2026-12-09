IF DB_ID('gis_pipeline') IS NULL
    CREATE DATABASE gis_pipeline;
GO
USE gis_pipeline;
GO

IF OBJECT_ID(N'dbo.sample', N'U') IS NOT NULL
    THROW 50001, N'Обнаружена старая структура базы. Для очистки выполните python -m app.main reset --yes, затем повторите init.', 1;
GO

IF OBJECT_ID('dbo.well') IS NULL
CREATE TABLE dbo.well (
    id            INT IDENTITY PRIMARY KEY,
    code          NVARCHAR(64)  NOT NULL UNIQUE,
    name          NVARCHAR(128) NULL,
    unit          NVARCHAR(16)  NULL,
    planned_depth FLOAT         NULL,
    schema_name   NVARCHAR(128) NULL
);
GO

IF OBJECT_ID('dbo.run') IS NULL
CREATE TABLE dbo.run (
    id          INT IDENTITY PRIMARY KEY,
    well_id     INT           NOT NULL REFERENCES dbo.well(id),
    source_file NVARCHAR(256) NOT NULL,
    uploaded_at DATETIME2     NOT NULL,
    step_m      FLOAT         NULL,
    units       NVARCHAR(16)  NULL,
    UNIQUE (well_id, source_file)
);
GO

IF COL_LENGTH('dbo.well', 'schema_name') IS NULL ALTER TABLE dbo.well ADD schema_name NVARCHAR(128) NULL;
IF COL_LENGTH('dbo.run', 'shift_m') IS NULL ALTER TABLE dbo.run ADD shift_m FLOAT NULL;
IF COL_LENGTH('dbo.run', 'shift_corr') IS NULL ALTER TABLE dbo.run ADD shift_corr FLOAT NULL;
IF COL_LENGTH('dbo.run', 'ref_run_id') IS NULL ALTER TABLE dbo.run ADD ref_run_id INT NULL REFERENCES dbo.run(id);
IF COL_LENGTH('dbo.run', 'ref_curve') IS NULL ALTER TABLE dbo.run ADD ref_curve NVARCHAR(32) NULL;
IF COL_LENGTH('dbo.run', 'n_rows') IS NULL ALTER TABLE dbo.run ADD n_rows INT NULL;
IF COL_LENGTH('dbo.run', 'n_missing') IS NULL ALTER TABLE dbo.run ADD n_missing INT NULL;
IF COL_LENGTH('dbo.run', 'n_dup_depth') IS NULL ALTER TABLE dbo.run ADD n_dup_depth INT NULL;
IF COL_LENGTH('dbo.run', 'analyzed_at') IS NULL ALTER TABLE dbo.run ADD analyzed_at DATETIME2 NULL;
IF COL_LENGTH('dbo.run', 'n_accepted') IS NULL ALTER TABLE dbo.run ADD n_accepted BIGINT NULL;
IF COL_LENGTH('dbo.run', 'n_rejected') IS NULL ALTER TABLE dbo.run ADD n_rejected BIGINT NULL;
IF COL_LENGTH('dbo.run', 'n_reconstructed') IS NULL ALTER TABLE dbo.run ADD n_reconstructed BIGINT NULL;
IF COL_LENGTH('dbo.run', 'grid_start_m') IS NULL ALTER TABLE dbo.run ADD grid_start_m FLOAT NULL;
IF COL_LENGTH('dbo.run', 'grid_points') IS NULL ALTER TABLE dbo.run ADD grid_points INT NULL;
GO
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;
SET QUOTED_IDENTIFIER ON;
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID(N'dbo.well') AND name = N'UX_well_schema')
    CREATE UNIQUE INDEX UX_well_schema ON dbo.well(schema_name) WHERE schema_name IS NOT NULL;
GO

-- Remove unused placeholders from earlier versions when upgrading.
DELETE w
FROM dbo.well AS w
WHERE w.schema_name IS NULL
  AND NOT EXISTS (SELECT 1 FROM dbo.run AS r WHERE r.well_id = w.id)
  AND ((w.code = N'A10' AND w.name = N'Скважина A10' AND w.unit = N'm' AND w.planned_depth = 2500)
    OR (w.code = N'NURSERY-1' AND w.name = N'Скважина Nursery-1' AND w.unit = N'ft' AND w.planned_depth = 9100));
GO
