/* Additive upgrade after 08. Existing purchases/payments/stock stay unchanged. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH('dbo.Expenses','EntryType') IS NULL
    ALTER TABLE dbo.Expenses ADD EntryType varchar(8) NOT NULL CONSTRAINT DF_Expenses_EntryType DEFAULT 'EXPENSE';
IF OBJECT_ID('dbo.PurchaseInvoices','U') IS NULL
CREATE TABLE dbo.PurchaseInvoices(
    ExpenseId bigint NOT NULL PRIMARY KEY,
    RestaurantId int NOT NULL,
    InvoiceNumber nvarchar(80) NOT NULL DEFAULT '',
    Subtotal decimal(14,2) NOT NULL CHECK(Subtotal>=0),
    Discount decimal(14,2) NOT NULL DEFAULT 0 CHECK(Discount>=0),
    Charges decimal(14,2) NOT NULL DEFAULT 0 CHECK(Charges>=0),
    IsLegacy bit NOT NULL DEFAULT 0,
    FOREIGN KEY(RestaurantId,ExpenseId) REFERENCES dbo.Expenses(RestaurantId,ExpenseId),
    UNIQUE(RestaurantId,ExpenseId),
    CONSTRAINT CK_PurchaseInvoices_Discount CHECK(Discount<=Subtotal)
);
IF OBJECT_ID('dbo.PurchaseLines','U') IS NULL
CREATE TABLE dbo.PurchaseLines(
    PurchaseLineId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,
    ExpenseId bigint NOT NULL,
    StockItemId int NOT NULL,
    ItemName nvarchar(120) NOT NULL,
    Quantity decimal(18,4) NOT NULL CHECK(Quantity>0),
    Unit varchar(10) NOT NULL CHECK(Unit IN('kg','g','litre','ml','pcs')),
    BaseQuantity decimal(18,4) NOT NULL CHECK(BaseQuantity>0),
    UnitRate decimal(14,4) NULL CHECK(UnitRate>=0),
    LineAmount decimal(14,2) NULL CHECK(LineAmount>=0),
    LegacyMovementId bigint NULL,
    FOREIGN KEY(RestaurantId,ExpenseId) REFERENCES dbo.PurchaseInvoices(RestaurantId,ExpenseId),
    FOREIGN KEY(RestaurantId,StockItemId) REFERENCES dbo.StockItems(RestaurantId,StockItemId)
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.PurchaseLines') AND name='UX_PurchaseLines_Legacy')
CREATE UNIQUE INDEX UX_PurchaseLines_Legacy ON dbo.PurchaseLines(LegacyMovementId) WHERE LegacyMovementId IS NOT NULL;
-- Classify old one-item receipts. Do not add any payments or stock movements.
EXEC(N'UPDATE e SET EntryType=''PURCHASE'' FROM dbo.Expenses e
    WHERE EXISTS(SELECT 1 FROM dbo.StockMovements m WHERE m.ExpenseId=e.ExpenseId AND m.Kind=''PURCHASE'')');
INSERT dbo.PurchaseInvoices(ExpenseId,RestaurantId,Subtotal,IsLegacy)
SELECT e.ExpenseId,e.RestaurantId,e.Total,1 FROM dbo.Expenses e
WHERE EXISTS(SELECT 1 FROM dbo.StockMovements m WHERE m.ExpenseId=e.ExpenseId AND m.Kind='PURCHASE')
AND NOT EXISTS(SELECT 1 FROM dbo.PurchaseInvoices p WHERE p.ExpenseId=e.ExpenseId);
-- Original rate/item cost breakdown was not captured before this version: retain NULL rather than invent it.
INSERT dbo.PurchaseLines(RestaurantId,ExpenseId,StockItemId,ItemName,Quantity,Unit,BaseQuantity,LegacyMovementId)
SELECT m.RestaurantId,m.ExpenseId,m.StockItemId,s.Name,m.Quantity,s.Unit,m.Quantity,m.StockMovementId
FROM dbo.StockMovements m JOIN dbo.StockItems s ON s.StockItemId=m.StockItemId
JOIN dbo.PurchaseInvoices p ON p.ExpenseId=m.ExpenseId AND p.IsLegacy=1
WHERE m.Kind='PURCHASE' AND NOT EXISTS(SELECT 1 FROM dbo.PurchaseLines l WHERE l.LegacyMovementId=m.StockMovementId);
COMMIT;
GO
