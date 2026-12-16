/* Additive. Stop cafe app and back up SQL database first. No provider keys in SQL. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.CustomerOtpChallenges','U') IS NULL
CREATE TABLE dbo.CustomerOtpChallenges(
    ChallengeId uniqueidentifier PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    Phone varchar(15) NOT NULL,IpHash char(64) NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    ExpiresAt datetime2(0) NOT NULL,Attempts int NOT NULL DEFAULT 0,
    Sent bit NOT NULL DEFAULT 0,Consumed bit NOT NULL DEFAULT 0
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.CustomerOtpChallenges') AND name='IX_CustomerOtp_Rate')
CREATE INDEX IX_CustomerOtp_Rate ON dbo.CustomerOtpChallenges(RestaurantId,CreatedAt) INCLUDE(Phone,IpHash);
IF OBJECT_ID('dbo.CustomerSessions','U') IS NULL
CREATE TABLE dbo.CustomerSessions(
    TokenHash char(64) PRIMARY KEY,RestaurantId int NOT NULL,CustomerId int NOT NULL,Phone varchar(15) NOT NULL,
    ExpiresAt datetime2(0) NOT NULL,
    FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId)
);
IF OBJECT_ID('dbo.OnlineCheckouts','U') IS NULL
CREATE TABLE dbo.OnlineCheckouts(
    CheckoutId uniqueidentifier PRIMARY KEY,RestaurantId int NOT NULL,CustomerId int NOT NULL,
    RequestId uniqueidentifier NOT NULL,PayloadHash char(64) NOT NULL,
    Snapshot nvarchar(max) NOT NULL CHECK(ISJSON(Snapshot)=1),
    Amount bigint NOT NULL CHECK(Amount BETWEEN 100 AND 1000000),
    GatewayMode varchar(4) NOT NULL CHECK(GatewayMode IN('test','live')),
    GatewayOrderId varchar(80) NOT NULL UNIQUE,GatewayPaymentId varchar(80) NULL,
    GatewayMethod varchar(30) NULL,
    GatewayPaymentCreatedAt datetime2(0) NULL,
    ExpiresAt datetime2(0) NOT NULL DEFAULT DATEADD(minute,15,SYSUTCDATETIME()),
    HonorExpired bit NOT NULL DEFAULT 0,
    PaymentStatus varchar(12) NOT NULL DEFAULT 'PENDING' CHECK(PaymentStatus IN('PENDING','CAPTURED','PAID')),
    PickupStatus varchar(12) NOT NULL DEFAULT 'NEW' CHECK(PickupStatus IN('NEW','PREPARING','READY','COLLECTED')),
    OrderId bigint NULL,
    LastError nvarchar(500) NOT NULL DEFAULT '',
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),CapturedAt datetime2(0) NULL,
    UpdatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),Version rowversion NOT NULL,
    UNIQUE(RestaurantId,CheckoutId),UNIQUE(RestaurantId,CustomerId,RequestId),
    FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId),
    FOREIGN KEY(RestaurantId,OrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    CHECK((PaymentStatus='PAID' AND OrderId IS NOT NULL) OR (PaymentStatus<>'PAID' AND OrderId IS NULL))
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.OnlineCheckouts') AND name='UX_OnlineCheckouts_Payment')
CREATE UNIQUE INDEX UX_OnlineCheckouts_Payment ON dbo.OnlineCheckouts(GatewayPaymentId) WHERE GatewayPaymentId IS NOT NULL;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.OnlineCheckouts') AND name='IX_OnlineCheckouts_Customer')
CREATE INDEX IX_OnlineCheckouts_Customer ON dbo.OnlineCheckouts(RestaurantId,CustomerId,CreatedAt);
-- Inactive audit actor; no password and no customer/staff login access.
INSERT dbo.AppUsers(RestaurantId,Username,DisplayName,RoleCode,IsActive)
SELECT r.RestaurantId,CONCAT(N'kaapi_portal_',r.RestaurantId),N'Customer online checkout','STAFF',0
FROM dbo.Restaurants r WHERE NOT EXISTS(SELECT 1 FROM dbo.AppUsers u WHERE u.Username=CONCAT(N'kaapi_portal_',r.RestaurantId));
-- Gateway receipts are identified separately from counter cash/UPI/card receipts.
DECLARE @Checks nvarchar(max)=N'';
SELECT @Checks=@Checks+N'ALTER TABLE dbo.Payments DROP CONSTRAINT '+QUOTENAME(name)+N';'
FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID('dbo.Payments') AND definition LIKE '%Method%';
IF @Checks<>N'' EXEC sys.sp_executesql @Checks;
ALTER TABLE dbo.Payments ADD CONSTRAINT CK_Payments_Method_Portal CHECK(Method IN('CASH','UPI','CARD','ONLINE'));
COMMIT;
GO
