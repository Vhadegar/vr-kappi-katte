USE [VR_Kappi_Katte];
GO
SELECT DB_NAME() AS DatabaseName,CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')) AS ServerName;
SELECT name AS TableName FROM sys.tables WHERE schema_id=SCHEMA_ID('dbo') ORDER BY name;
SELECT Username,RoleCode,IsActive FROM dbo.AppUsers;
SELECT r.Name,COUNT(t.TableId) AS TableCount FROM dbo.Restaurants r LEFT JOIN dbo.DiningTables t ON t.RestaurantId=r.RestaurantId GROUP BY r.Name;
SELECT PlanCode,MonthlyFee,SetupFee,GraceDays FROM dbo.Plans;
SELECT * FROM dbo.vSubscriptionStatus;
SELECT name AS ProcedureName FROM sys.procedures WHERE name IN('SettleOrder','RecordSubscriptionRenewal');
SELECT OBJECT_ID('dbo.AppSessions') AS SessionTableObjectId;
DBCC CHECKCONSTRAINTS WITH ALL_CONSTRAINTS;
GO
