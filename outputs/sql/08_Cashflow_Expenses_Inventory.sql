/* Additive upgrade. Run in SSMS as database administrator after 01,02,03,06.
   Preserves existing bills, orders, passwords and subscriptions.
*/
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID(N'dbo.FinanceRequests',N'U') IS NULL
CREATE TABLE dbo.FinanceRequests(
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    RequestId uniqueidentifier NOT NULL,
    PayloadHash char(64) NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    PRIMARY KEY(RestaurantId,RequestId)
);
IF OBJECT_ID(N'dbo.CashOpenings',N'U') IS NULL
CREATE TABLE dbo.CashOpenings(
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    BusinessDate date NOT NULL,
    Amount decimal(14,2) NOT NULL CHECK(Amount>=0),
    Reason nvarchar(500) NOT NULL,
    CreatedBy int NOT NULL,
    UpdatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    PRIMARY KEY(RestaurantId,BusinessDate),
    FOREIGN KEY(RestaurantId,CreatedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId)
);
IF OBJECT_ID(N'dbo.CashMovements',N'U') IS NULL
CREATE TABLE dbo.CashMovements(
    CashMovementId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    BusinessDate date NOT NULL,
    Kind varchar(12) NOT NULL CHECK(Kind IN('ADD','WITHDRAW')),
    Amount decimal(14,2) NOT NULL CHECK(Amount>0),
    Reason nvarchar(500) NOT NULL,
    CreatedBy int NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    FOREIGN KEY(RestaurantId,CreatedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId)
);
IF OBJECT_ID(N'dbo.Expenses',N'U') IS NULL
CREATE TABLE dbo.Expenses(
    ExpenseId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    BusinessDate date NOT NULL,
    Category nvarchar(30) NOT NULL,
    Supplier nvarchar(120) NOT NULL DEFAULT '',
    Description nvarchar(500) NOT NULL,
    Total decimal(14,2) NOT NULL CHECK(Total>0),
    IsVoided bit NOT NULL DEFAULT 0,
    CreatedBy int NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    UNIQUE(RestaurantId,ExpenseId),
    FOREIGN KEY(RestaurantId,CreatedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId)
);
IF OBJECT_ID(N'dbo.ExpensePayments',N'U') IS NULL
CREATE TABLE dbo.ExpensePayments(
    ExpensePaymentId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,
    ExpenseId bigint NOT NULL,
    BusinessDate date NOT NULL,
    Amount decimal(14,2) NOT NULL CHECK(Amount>0),
    Method varchar(10) NOT NULL CHECK(Method IN('CASH','UPI','CARD','BANK')),
    Reference nvarchar(120) NOT NULL DEFAULT '',
    CreatedBy int NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    FOREIGN KEY(RestaurantId,ExpenseId) REFERENCES dbo.Expenses(RestaurantId,ExpenseId),
    FOREIGN KEY(RestaurantId,CreatedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId)
);
IF OBJECT_ID(N'dbo.StockItems',N'U') IS NULL
CREATE TABLE dbo.StockItems(
    StockItemId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    Name nvarchar(120) NOT NULL,
    Category nvarchar(30) NOT NULL,
    Unit varchar(10) NOT NULL CHECK(Unit IN('kg','g','litre','ml','pcs')),
    MinimumQuantity decimal(18,4) NOT NULL DEFAULT 0 CHECK(MinimumQuantity>=0),
    UNIQUE(RestaurantId,Name),
    UNIQUE(RestaurantId,StockItemId)
);
IF OBJECT_ID(N'dbo.RecipeIngredients',N'U') IS NULL
CREATE TABLE dbo.RecipeIngredients(
    RestaurantId int NOT NULL,
    MenuItemId int NOT NULL,
    StockItemId int NOT NULL,
    Quantity decimal(18,4) NOT NULL CHECK(Quantity>0),
    PRIMARY KEY(RestaurantId,MenuItemId,StockItemId),
    FOREIGN KEY(RestaurantId,MenuItemId) REFERENCES dbo.MenuItems(RestaurantId,MenuItemId),
    FOREIGN KEY(RestaurantId,StockItemId) REFERENCES dbo.StockItems(RestaurantId,StockItemId)
);
IF OBJECT_ID(N'dbo.StockMovements',N'U') IS NULL
CREATE TABLE dbo.StockMovements(
    StockMovementId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,
    StockItemId int NOT NULL,
    BusinessDate date NOT NULL,
    Quantity decimal(18,4) NOT NULL CHECK(Quantity<>0),
    Kind varchar(15) NOT NULL CHECK(Kind IN('OPENING','PURCHASE','RECIPE','USAGE','WASTE','ADJUSTMENT','VOID_PURCHASE')),
    ExpenseId bigint NULL,
    OrderId bigint NULL,
    Reason nvarchar(500) NOT NULL,
    CreatedBy int NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    FOREIGN KEY(RestaurantId,StockItemId) REFERENCES dbo.StockItems(RestaurantId,StockItemId),
    FOREIGN KEY(RestaurantId,ExpenseId) REFERENCES dbo.Expenses(RestaurantId,ExpenseId),
    FOREIGN KEY(RestaurantId,OrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,CreatedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId)
);
IF COL_LENGTH('dbo.OrderItems','StockAccountedQuantity') IS NULL
BEGIN
    ALTER TABLE dbo.OrderItems ADD StockAccountedQuantity int NOT NULL CONSTRAINT DF_OrderItems_StockAccounted DEFAULT 0;
    -- Old kitchen tickets predate stock tracking; never consume them retrospectively.
    EXEC(N'UPDATE dbo.OrderItems SET StockAccountedQuantity=SentQuantity');
END;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.StockMovements') AND name='IX_StockMovements_Balance')
CREATE INDEX IX_StockMovements_Balance ON dbo.StockMovements(RestaurantId,StockItemId) INCLUDE(Quantity);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.ExpensePayments') AND name='IX_ExpensePayments_Date')
CREATE INDEX IX_ExpensePayments_Date ON dbo.ExpensePayments(RestaurantId,BusinessDate) INCLUDE(ExpenseId,Method,Amount);
COMMIT;
GO
PRINT 'Cash-flow, expense and ingredient stock schema ready. Run 09 for existing Dell runtime account permissions.';
