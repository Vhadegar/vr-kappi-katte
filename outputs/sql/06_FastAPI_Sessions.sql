USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID(N'dbo.AppSessions',N'U') IS NULL
CREATE TABLE dbo.AppSessions (
    TokenHash char(64) NOT NULL PRIMARY KEY,
    UserId int NOT NULL REFERENCES dbo.AppUsers(UserId),
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    ExpiresAt datetime2(0) NOT NULL
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.AppSessions') AND name='IX_AppSessions_Expires')
CREATE INDEX IX_AppSessions_Expires ON dbo.AppSessions(ExpiresAt);
COMMIT;
GO
