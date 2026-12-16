/* Run with cafe app stopped. Retains internal IDs, bills and loyalty links. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRY
BEGIN TRANSACTION;
IF COL_LENGTH('dbo.Orders','SuccessfulNumber') IS NULL
    EXEC(N'ALTER TABLE dbo.Orders ADD SuccessfulNumber bigint NULL;');
-- Dynamic batch supports both first install and a repeat run.
DECLARE @NumberSql nvarchar(max)=N'
-- Each cafe has its own sequence; existing assigned numbers are preserved.
WITH Missing AS (
    SELECT o.OrderId,
      ROW_NUMBER() OVER(PARTITION BY o.RestaurantId ORDER BY COALESCE(o.ClosedAt,o.OpenedAt),o.OrderId) AS n,
      (SELECT COALESCE(MAX(x.SuccessfulNumber),0) FROM dbo.Orders x WHERE x.RestaurantId=o.RestaurantId) AS base
    FROM dbo.Orders o WHERE o.Status IN(''PAID'',''PENDING'') AND o.SuccessfulNumber IS NULL
)
UPDATE o SET SuccessfulNumber=m.base+m.n FROM dbo.Orders o JOIN Missing m ON m.OrderId=o.OrderId;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(''dbo.Orders'') AND name=''UX_Orders_SuccessfulNumber'')
CREATE UNIQUE INDEX UX_Orders_SuccessfulNumber ON dbo.Orders(RestaurantId,SuccessfulNumber) WHERE SuccessfulNumber IS NOT NULL;';
EXEC sys.sp_executesql @NumberSql;
COMMIT;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT>0 ROLLBACK;
    THROW;
END CATCH;
GO
