/* Back up VR_Kappi_Katte, stop the app, then run as database administrator.
   Preserves all existing payments. OPEN continues to mean table occupied;
   PENDING means finalised bill with the table released for another guest.
*/
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.Customers','U') IS NULL
CREATE TABLE dbo.Customers(
    CustomerId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    Name nvarchar(120) NOT NULL,
    Phone nvarchar(30) NOT NULL DEFAULT '',
    Note nvarchar(500) NOT NULL DEFAULT '',
    UpdatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    UNIQUE(RestaurantId,CustomerId)
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.Customers') AND name='UX_Customers_Phone')
CREATE UNIQUE INDEX UX_Customers_Phone ON dbo.Customers(RestaurantId,Phone) WHERE Phone<>'';
IF COL_LENGTH('dbo.Orders','CustomerId') IS NULL
BEGIN
    ALTER TABLE dbo.Orders ADD CustomerId int NULL,
        CustomerName nvarchar(120) NOT NULL CONSTRAINT DF_Orders_CustomerName DEFAULT '',
        CustomerPhone nvarchar(30) NOT NULL CONSTRAINT DF_Orders_CustomerPhone DEFAULT '',
        CustomerNote nvarchar(500) NOT NULL CONSTRAINT DF_Orders_CustomerNote DEFAULT '',
        DueOn date NULL,PendingAt datetime2(0) NULL;
END;
IF NOT EXISTS(SELECT 1 FROM sys.foreign_keys WHERE name='FK_Orders_Customer')
ALTER TABLE dbo.Orders ADD CONSTRAINT FK_Orders_Customer FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId);

-- Replace only the existing status/closure checks so PENDING is a valid released state.
DECLARE @Checks nvarchar(max)=N'';
SELECT @Checks=@Checks+N'ALTER TABLE dbo.Orders DROP CONSTRAINT '+QUOTENAME(name)+N';'
FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID('dbo.Orders') AND definition LIKE '%Status%';
IF @Checks<>N'' EXEC sp_executesql @Checks;
ALTER TABLE dbo.Orders ADD CONSTRAINT CK_Orders_Status CHECK(Status IN('OPEN','PENDING','PAID','CANCELLED'));
ALTER TABLE dbo.Orders ADD CONSTRAINT CK_Orders_Close CHECK(
    (Status='OPEN' AND ClosedAt IS NULL AND ClosedBy IS NULL) OR
    (Status IN('PAID','PENDING') AND ClosedAt IS NOT NULL AND ClosedBy IS NOT NULL) OR
    (Status='CANCELLED' AND ClosedAt IS NOT NULL AND ClosedBy IS NOT NULL AND CancellationReason IS NOT NULL AND LEN(LTRIM(RTRIM(CancellationReason)))>0));

-- Remove the one-payment-per-bill restriction, retaining unique RequestId retries.
DECLARE @Unique nvarchar(max)=N'';
SELECT @Unique=@Unique+N'ALTER TABLE dbo.Payments DROP CONSTRAINT '+QUOTENAME(k.name)+N';'
FROM sys.key_constraints k
WHERE k.parent_object_id=OBJECT_ID('dbo.Payments') AND k.type='UQ'
AND (SELECT COUNT(*) FROM sys.index_columns ic WHERE ic.object_id=k.parent_object_id AND ic.index_id=k.unique_index_id AND ic.key_ordinal>0)=1
AND EXISTS(SELECT 1 FROM sys.index_columns ic JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
           WHERE ic.object_id=k.parent_object_id AND ic.index_id=k.unique_index_id AND c.name='BillId');
IF @Unique<>N'' EXEC sp_executesql @Unique;
IF COL_LENGTH('dbo.Payments','ReceivedOn') IS NULL
BEGIN
    ALTER TABLE dbo.Payments ADD ReceivedOn date NULL,RecordedBy int NULL REFERENCES dbo.AppUsers(UserId);
    EXEC(N'UPDATE p SET ReceivedOn=CONVERT(date,p.PaidAt AT TIME ZONE ''UTC'' AT TIME ZONE ''India Standard Time''),RecordedBy=b.IssuedBy FROM dbo.Payments p JOIN dbo.Bills b ON b.BillId=p.BillId');
    ALTER TABLE dbo.Payments ALTER COLUMN ReceivedOn date NOT NULL;
    ALTER TABLE dbo.Payments ADD CONSTRAINT DF_Payments_ReceivedOn DEFAULT(CONVERT(date,DATEADD(minute,330,SYSUTCDATETIME()))) FOR ReceivedOn;
END;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.Payments') AND name='IX_Payments_Bill')
CREATE INDEX IX_Payments_Bill ON dbo.Payments(BillId) INCLUDE(Amount,Method,ReceivedOn);
COMMIT;
GO
