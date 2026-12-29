USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF NOT EXISTS(SELECT 1 FROM dbo.MenuCategories WHERE CategoryCode='EGG')
    INSERT dbo.MenuCategories(CategoryCode,Name) VALUES('EGG',N'Egg');
IF COL_LENGTH('dbo.MenuItems','HalfPrice') IS NULL
    ALTER TABLE dbo.MenuItems ADD HalfPrice decimal(12,2) NULL CONSTRAINT CK_MenuItems_HalfPrice CHECK(HalfPrice>0);
IF COL_LENGTH('dbo.OrderItems','SizeCode') IS NULL
    ALTER TABLE dbo.OrderItems ADD SizeCode varchar(10) NOT NULL CONSTRAINT DF_OrderItems_Size DEFAULT 'STANDARD'
        CONSTRAINT CK_OrderItems_Size CHECK(SizeCode IN('STANDARD','FULL','HALF'));
COMMIT;
GO
