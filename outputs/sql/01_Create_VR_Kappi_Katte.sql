/* Run in SSMS connected to localhost with Windows Authentication.
   Creates a NEW, SEPARATE database. Does not alter VR_Automobiles.
   Requires permission to create a database. SQL Server 2016 SP1+.
   Existing tables are preserved; this is an initial schema, not a migration tool.
*/
USE [master];
GO
IF DB_ID(N'VR_Kappi_Katte') IS NULL
    EXEC(N'CREATE DATABASE [VR_Kappi_Katte]');
GO
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'dbo.Restaurants',N'U') IS NULL
CREATE TABLE dbo.Restaurants (
    RestaurantId int IDENTITY PRIMARY KEY,
    Name nvarchar(120) NOT NULL,
    Address nvarchar(500) NULL,
    Phone nvarchar(30) NULL,
    TaxRegistrationNumber nvarchar(50) NULL,
    CurrencyCode char(3) NOT NULL DEFAULT 'INR',
    TimeZoneId nvarchar(80) NOT NULL DEFAULT N'India Standard Time',
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME()
);

IF OBJECT_ID(N'dbo.AppRoles',N'U') IS NULL
CREATE TABLE dbo.AppRoles (
    RoleCode varchar(20) PRIMARY KEY,
    Description nvarchar(200) NOT NULL
);

IF OBJECT_ID(N'dbo.AppUsers',N'U') IS NULL
CREATE TABLE dbo.AppUsers (
    UserId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    Username nvarchar(80) NOT NULL,
    DisplayName nvarchar(120) NOT NULL,
    RoleCode varchar(20) NOT NULL REFERENCES dbo.AppRoles(RoleCode),
    PasswordHash nvarchar(512) NULL,
    IsActive bit NOT NULL DEFAULT 0,
    FailedLoginCount int NOT NULL DEFAULT 0 CHECK(FailedLoginCount >= 0),
    LockedUntil datetime2(0) NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    Version rowversion,
    CONSTRAINT UQ_AppUsers_Username UNIQUE(Username),
    CONSTRAINT UQ_AppUsers_RestaurantUser UNIQUE(RestaurantId,UserId),
    CONSTRAINT CK_AppUsers_Password CHECK(IsActive=0 OR PasswordHash IS NOT NULL)
);

IF OBJECT_ID(N'dbo.DiningTables',N'U') IS NULL
CREATE TABLE dbo.DiningTables (
    TableId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    TableNumber int NOT NULL CHECK(TableNumber > 0),
    Label nvarchar(80) NOT NULL,
    IsActive bit NOT NULL DEFAULT 1,
    CONSTRAINT UQ_DiningTables_Number UNIQUE(RestaurantId,TableNumber),
    CONSTRAINT UQ_DiningTables_RestaurantTable UNIQUE(RestaurantId,TableId)
);

IF OBJECT_ID(N'dbo.MenuCategories',N'U') IS NULL
CREATE TABLE dbo.MenuCategories (
    CategoryCode varchar(20) PRIMARY KEY,
    Name nvarchar(80) NOT NULL
);

IF OBJECT_ID(N'dbo.MenuItems',N'U') IS NULL
CREATE TABLE dbo.MenuItems (
    MenuItemId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    CategoryCode varchar(20) NOT NULL REFERENCES dbo.MenuCategories(CategoryCode),
    Name nvarchar(120) NOT NULL,
    Unit nvarchar(30) NOT NULL DEFAULT N'portion',
    Price decimal(12,2) NOT NULL CHECK(Price >= 0),
    TaxRate decimal(5,2) NOT NULL DEFAULT 0 CHECK(TaxRate BETWEEN 0 AND 100),
    IsAvailable bit NOT NULL DEFAULT 1,
    Version rowversion,
    CONSTRAINT UQ_MenuItems_Name UNIQUE(RestaurantId,Name,Unit),
    CONSTRAINT UQ_MenuItems_RestaurantItem UNIQUE(RestaurantId,MenuItemId)
);

IF OBJECT_ID(N'dbo.Orders',N'U') IS NULL
CREATE TABLE dbo.Orders (
    OrderId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    TableId int NOT NULL,
    Status varchar(12) NOT NULL DEFAULT 'OPEN' CHECK(Status IN('OPEN','PAID','CANCELLED')),
    OpenedBy int NOT NULL,
    OpenedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    ClosedBy int NULL,
    ClosedAt datetime2(0) NULL,
    Discount decimal(12,2) NOT NULL DEFAULT 0 CHECK(Discount >= 0),
    Note nvarchar(500) NULL,
    CancellationReason nvarchar(500) NULL,
    Version rowversion,
    FOREIGN KEY(RestaurantId,TableId) REFERENCES dbo.DiningTables(RestaurantId,TableId),
    FOREIGN KEY(RestaurantId,OpenedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId),
    FOREIGN KEY(RestaurantId,ClosedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId),
    CONSTRAINT UQ_Orders_RestaurantOrder UNIQUE(RestaurantId,OrderId),
    CONSTRAINT CK_Orders_Close CHECK(
        (Status='OPEN' AND ClosedAt IS NULL AND ClosedBy IS NULL) OR
        (Status='PAID' AND ClosedAt IS NOT NULL AND ClosedBy IS NOT NULL) OR
        (Status='CANCELLED' AND ClosedAt IS NOT NULL AND ClosedBy IS NOT NULL AND LEN(LTRIM(RTRIM(CancellationReason)))>0 AND CancellationReason IS NOT NULL))
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(N'dbo.Orders') AND name=N'UX_Orders_OpenTable')
CREATE UNIQUE INDEX UX_Orders_OpenTable ON dbo.Orders(RestaurantId,TableId) WHERE Status='OPEN';

IF OBJECT_ID(N'dbo.OrderItems',N'U') IS NULL
CREATE TABLE dbo.OrderItems (
    OrderItemId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,
    OrderId bigint NOT NULL,
    MenuItemId int NOT NULL,
    ItemName nvarchar(120) NOT NULL,
    CategoryCode varchar(20) NOT NULL REFERENCES dbo.MenuCategories(CategoryCode),
    Unit nvarchar(30) NOT NULL,
    UnitPrice decimal(12,2) NOT NULL CHECK(UnitPrice >= 0),
    TaxRate decimal(5,2) NOT NULL CHECK(TaxRate BETWEEN 0 AND 100),
    Quantity int NOT NULL CHECK(Quantity BETWEEN 1 AND 999),
    SentQuantity int NOT NULL DEFAULT 0,
    Note nvarchar(250) NULL,
    CONSTRAINT CK_OrderItems_Sent CHECK(SentQuantity BETWEEN 0 AND Quantity),
    FOREIGN KEY(RestaurantId,OrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,MenuItemId) REFERENCES dbo.MenuItems(RestaurantId,MenuItemId),
    CONSTRAINT UQ_OrderItems_OrderLine UNIQUE(OrderId,OrderItemId)
);

IF OBJECT_ID(N'dbo.KitchenTickets',N'U') IS NULL
CREATE TABLE dbo.KitchenTickets (
    TicketId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,
    OrderId bigint NOT NULL,
    CreatedBy int NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    FOREIGN KEY(RestaurantId,OrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,CreatedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId),
    CONSTRAINT UQ_KitchenTickets_OrderTicket UNIQUE(OrderId,TicketId)
);

IF OBJECT_ID(N'dbo.KitchenTicketItems',N'U') IS NULL
CREATE TABLE dbo.KitchenTicketItems (
    TicketId bigint NOT NULL,
    OrderId bigint NOT NULL,
    OrderItemId bigint NOT NULL,
    Quantity int NOT NULL CHECK(Quantity > 0),
    PRIMARY KEY(TicketId,OrderItemId),
    FOREIGN KEY(OrderId,TicketId) REFERENCES dbo.KitchenTickets(OrderId,TicketId),
    FOREIGN KEY(OrderId,OrderItemId) REFERENCES dbo.OrderItems(OrderId,OrderItemId)
);

IF OBJECT_ID(N'dbo.Bills',N'U') IS NULL
CREATE TABLE dbo.Bills (
    BillId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,
    OrderId bigint NOT NULL UNIQUE,
    BillNumber AS ('KK'+RIGHT('00000000'+CONVERT(varchar(20),BillId),CASE WHEN LEN(CONVERT(varchar(20),BillId))>8 THEN LEN(CONVERT(varchar(20),BillId)) ELSE 8 END)) PERSISTED,
    Subtotal decimal(14,2) NOT NULL CHECK(Subtotal >= 0),
    Discount decimal(14,2) NOT NULL CHECK(Discount >= 0),
    TaxTotal decimal(14,2) NOT NULL CHECK(TaxTotal >= 0),
    GrandTotal decimal(14,2) NOT NULL CHECK(GrandTotal >= 0),
    IssuedBy int NOT NULL,
    IssuedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    FOREIGN KEY(RestaurantId,OrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,IssuedBy) REFERENCES dbo.AppUsers(RestaurantId,UserId),
    CONSTRAINT CK_Bills_Totals CHECK(Discount<=Subtotal AND GrandTotal=Subtotal-Discount+TaxTotal)
);

IF OBJECT_ID(N'dbo.Payments',N'U') IS NULL
CREATE TABLE dbo.Payments (
    PaymentId bigint IDENTITY PRIMARY KEY,
    BillId bigint NOT NULL UNIQUE REFERENCES dbo.Bills(BillId),
    Method varchar(10) NOT NULL CHECK(Method IN('CASH','UPI','CARD')),
    Amount decimal(14,2) NOT NULL CHECK(Amount >= 0),
    Reference nvarchar(120) NULL,
    PaidAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    RequestId uniqueidentifier NOT NULL UNIQUE
);

IF OBJECT_ID(N'dbo.Plans',N'U') IS NULL
CREATE TABLE dbo.Plans (
    PlanId int IDENTITY PRIMARY KEY,
    PlanCode varchar(30) NOT NULL UNIQUE,
    Name nvarchar(100) NOT NULL,
    MonthlyFee decimal(12,2) NOT NULL CHECK(MonthlyFee >= 0),
    SetupFee decimal(12,2) NOT NULL DEFAULT 0 CHECK(SetupFee >= 0),
    GraceDays int NOT NULL DEFAULT 7 CHECK(GraceDays BETWEEN 0 AND 90),
    IsActive bit NOT NULL DEFAULT 1
);

IF OBJECT_ID(N'dbo.Subscriptions',N'U') IS NULL
CREATE TABLE dbo.Subscriptions (
    SubscriptionId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL UNIQUE REFERENCES dbo.Restaurants(RestaurantId),
    PlanId int NOT NULL REFERENCES dbo.Plans(PlanId),
    AgreedMonthlyFee decimal(12,2) NOT NULL CHECK(AgreedMonthlyFee >= 0),
    GraceDays int NOT NULL CHECK(GraceDays BETWEEN 0 AND 90),
    StartsOn date NOT NULL,
    PaidThrough date NOT NULL,
    IsSuspended bit NOT NULL DEFAULT 0,
    Version rowversion,
    CHECK(PaidThrough>=StartsOn)
);

IF OBJECT_ID(N'dbo.SubscriptionPayments',N'U') IS NULL
CREATE TABLE dbo.SubscriptionPayments (
    SubscriptionPaymentId bigint IDENTITY PRIMARY KEY,
    SubscriptionId int NOT NULL REFERENCES dbo.Subscriptions(SubscriptionId),
    Amount decimal(12,2) NOT NULL CHECK(Amount > 0),
    PeriodStart date NOT NULL,
    PeriodEnd date NOT NULL,
    Method varchar(20) NOT NULL CHECK(Method IN('CASH','UPI','CARD','BANK')),
    Reference nvarchar(120) NULL,
    RecordedBy int NOT NULL REFERENCES dbo.AppUsers(UserId),
    PaidAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    RequestId uniqueidentifier NOT NULL UNIQUE,
    CHECK(PeriodEnd>=PeriodStart)
);

IF OBJECT_ID(N'dbo.AuditLog',N'U') IS NULL
CREATE TABLE dbo.AuditLog (
    AuditId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    ActorId int NULL,
    Action varchar(60) NOT NULL,
    EntityType varchar(40) NOT NULL,
    EntityId bigint NULL,
    Detail nvarchar(max) NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    FOREIGN KEY(RestaurantId,ActorId) REFERENCES dbo.AppUsers(RestaurantId,UserId)
);

IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.OrderItems') AND name='IX_OrderItems_Order')
CREATE INDEX IX_OrderItems_Order ON dbo.OrderItems(OrderId);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.Bills') AND name='IX_Bills_IssuedAt')
CREATE INDEX IX_Bills_IssuedAt ON dbo.Bills(RestaurantId,IssuedAt);
COMMIT;
GO

CREATE OR ALTER VIEW dbo.vOrderTotals AS
WITH Base AS (
    SELECT o.OrderId,o.RestaurantId,o.Discount,
        COALESCE(SUM(CONVERT(decimal(18,2),i.UnitPrice*i.Quantity)),0) AS Subtotal
    FROM dbo.Orders o LEFT JOIN dbo.OrderItems i ON i.OrderId=o.OrderId
    GROUP BY o.OrderId,o.RestaurantId,o.Discount
), Totals AS (
    SELECT b.OrderId,b.RestaurantId,b.Subtotal,b.Discount,
        COALESCE(SUM(CONVERT(decimal(18,2),ROUND(
            CONVERT(decimal(18,2),i.UnitPrice*i.Quantity)*
            CONVERT(decimal(19,16),(CONVERT(decimal(19,2),b.Subtotal)-CONVERT(decimal(19,2),b.Discount))/NULLIF(CONVERT(decimal(19,2),b.Subtotal),0))*
            CONVERT(decimal(7,4),i.TaxRate/100.0),2))),0) AS TaxTotal
    FROM Base b LEFT JOIN dbo.OrderItems i ON i.OrderId=b.OrderId
    GROUP BY b.OrderId,b.RestaurantId,b.Subtotal,b.Discount
)
SELECT OrderId,RestaurantId,Subtotal,Discount,TaxTotal,
    Subtotal-Discount+TaxTotal AS GrandTotal FROM Totals;
GO
CREATE OR ALTER VIEW dbo.vSubscriptionStatus AS
SELECT s.SubscriptionId,s.RestaurantId,p.Name AS PlanName,s.AgreedMonthlyFee,
    s.StartsOn,s.PaidThrough,s.GraceDays,s.IsSuspended,DATEADD(day,1,s.PaidThrough) AS NextDueOn,
    DATEADD(day,s.GraceDays,s.PaidThrough) AS GraceEndsOn,
    CASE WHEN s.IsSuspended=1 THEN 'SUSPENDED'
         WHEN CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'India Standard Time')<s.StartsOn THEN 'PENDING'
         WHEN CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'India Standard Time')<=s.PaidThrough THEN 'ACTIVE'
         WHEN CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'India Standard Time')<=DATEADD(day,s.GraceDays,s.PaidThrough) THEN 'GRACE'
         ELSE 'EXPIRED' END AS Status
FROM dbo.Subscriptions s JOIN dbo.Plans p ON p.PlanId=s.PlanId;
GO
PRINT 'VR_Kappi_Katte schema ready. Run 02_Seed_VR_Kappi_Katte.sql next.';
