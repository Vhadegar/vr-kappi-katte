/* Stop the app and back up VR_Kappi_Katte before applying as database administrator. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH('dbo.Orders','OrderType') IS NULL
BEGIN
    ALTER TABLE dbo.Orders ADD OrderType varchar(12) NOT NULL CONSTRAINT DF_Orders_OrderType DEFAULT 'DINE_IN',
        PackingCharge decimal(12,2) NOT NULL CONSTRAINT DF_Orders_Packing DEFAULT 0;
    DROP INDEX UX_Orders_OpenTable ON dbo.Orders;
    ALTER TABLE dbo.Orders ALTER COLUMN TableId int NULL;
    EXEC(N'ALTER TABLE dbo.Orders ADD CONSTRAINT CK_Orders_Type CHECK ((OrderType=''DINE_IN'' AND TableId IS NOT NULL AND PackingCharge=0) OR (OrderType=''PARCEL'' AND TableId IS NULL AND PackingCharge>=0))');
    CREATE UNIQUE INDEX UX_Orders_OpenTable ON dbo.Orders(RestaurantId,TableId) WHERE Status='OPEN' AND TableId IS NOT NULL;
END;
IF COL_LENGTH('dbo.Bills','PackingCharge') IS NULL
BEGIN
    ALTER TABLE dbo.Bills ADD PackingCharge decimal(12,2) NOT NULL CONSTRAINT DF_Bills_Packing DEFAULT 0;
    ALTER TABLE dbo.Bills DROP CONSTRAINT CK_Bills_Totals;
    EXEC(N'ALTER TABLE dbo.Bills ADD CONSTRAINT CK_Bills_Totals CHECK(Discount<=Subtotal AND PackingCharge>=0 AND GrandTotal=Subtotal-Discount+TaxTotal+PackingCharge)');
END;
COMMIT;
GO
