IF DB_ID('gis_pipeline') IS NULL
    CREATE DATABASE gis_pipeline;
GO
USE gis_pipeline;
GO

IF OBJECT_ID('dbo.well') IS NULL
CREATE TABLE dbo.well (
    id            INT IDENTITY PRIMARY KEY,
    code          NVARCHAR(64)  NOT NULL UNIQUE,
    name          NVARCHAR(128) NULL,
    unit          NVARCHAR(16)  NULL,
    planned_depth FLOAT         NULL
);
GO

IF OBJECT_ID('dbo.run') IS NULL
CREATE TABLE dbo.run (
    id          INT IDENTITY PRIMARY KEY,
    well_id     INT           NOT NULL REFERENCES dbo.well(id),
    source_file NVARCHAR(256) NOT NULL,
    uploaded_at DATETIME2     NOT NULL,
    step_m      FLOAT         NULL,
    units       NVARCHAR(16)  NULL
);
GO

IF OBJECT_ID('dbo.sample') IS NULL
CREATE TABLE dbo.sample (
    id      BIGINT IDENTITY PRIMARY KEY,
    run_id  INT          NOT NULL REFERENCES dbo.run(id),
    curve   NVARCHAR(32) NOT NULL,
    depth_m FLOAT        NOT NULL,
    value   FLOAT        NOT NULL
);
GO

IF OBJECT_ID('dbo.rejected') IS NULL
CREATE TABLE dbo.rejected (
    id      BIGINT IDENTITY PRIMARY KEY,
    run_id  INT           NOT NULL REFERENCES dbo.run(id),
    curve   NVARCHAR(32)  NULL,
    depth_m FLOAT         NULL,
    reason  NVARCHAR(256) NOT NULL
);
GO

IF OBJECT_ID('dbo.anomaly') IS NULL
CREATE TABLE dbo.anomaly (
    id          BIGINT IDENTITY PRIMARY KEY,
    run_id      INT          NOT NULL REFERENCES dbo.run(id),
    curve       NVARCHAR(32) NOT NULL,
    depth_from  FLOAT        NOT NULL,
    depth_to    FLOAT        NOT NULL,
    kind        NVARCHAR(32) NOT NULL,
    detected_at DATETIME2    NOT NULL
);
GO

IF NOT EXISTS (SELECT 1 FROM dbo.well)
INSERT INTO dbo.well (code, name, unit, planned_depth) VALUES
    (N'A10',       N'Скважина A10',       N'm',  2500.0),
    (N'NURSERY-1', N'Скважина Nursery-1', N'ft', 9100.0);
GO