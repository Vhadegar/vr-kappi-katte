/* Additive upgrade. Back up the cafe database and stop the cafe app first.
   No historical sales are credited and no offer is enabled automatically. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.LoyaltyOffers','U') IS NULL
CREATE TABLE dbo.LoyaltyOffers(
    OfferId int IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    Name nvarchar(120) NOT NULL,
    Kind varchar(12) NOT NULL CHECK(Kind IN ('STAMPS','FESTIVAL')),
    Code varchar(30) NULL,
    StartsOn date NOT NULL, EndsOn date NOT NULL,
    Target int NOT NULL CHECK(Target BETWEEN 1 AND 10000),
    RewardKind varchar(12) NOT NULL CHECK(RewardKind IN ('FREE_ITEM','FIXED','PERCENT')),
    RewardItemId int NULL,
    RewardValue decimal(12,2) NOT NULL CHECK(RewardValue>=0),
    MinimumSpend decimal(12,2) NOT NULL CHECK(MinimumSpend>=0),
    ValidDays int NOT NULL CHECK(ValidDays BETWEEN 1 AND 365),
    IsEnabled bit NOT NULL DEFAULT 1,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    CreatedBy int NOT NULL REFERENCES dbo.AppUsers(UserId),
    Version rowversion NOT NULL,
    UNIQUE(RestaurantId,OfferId),
    CHECK(EndsOn>=StartsOn),
    CHECK((Kind='FESTIVAL' AND Code IS NOT NULL) OR (Kind='STAMPS' AND Code IS NULL)),
    FOREIGN KEY(RestaurantId,RewardItemId) REFERENCES dbo.MenuItems(RestaurantId,MenuItemId)
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyOffers') AND name='UX_LoyaltyOffer_Code')
CREATE UNIQUE INDEX UX_LoyaltyOffer_Code ON dbo.LoyaltyOffers(RestaurantId,Code) WHERE Code IS NOT NULL;
IF OBJECT_ID('dbo.LoyaltyOfferItems','U') IS NULL
CREATE TABLE dbo.LoyaltyOfferItems(
    RestaurantId int NOT NULL,OfferId int NOT NULL,MenuItemId int NOT NULL,
    PRIMARY KEY(OfferId,MenuItemId),
    FOREIGN KEY(RestaurantId,OfferId) REFERENCES dbo.LoyaltyOffers(RestaurantId,OfferId),
    FOREIGN KEY(RestaurantId,MenuItemId) REFERENCES dbo.MenuItems(RestaurantId,MenuItemId)
);
IF OBJECT_ID('dbo.LoyaltyEarnings','U') IS NULL
CREATE TABLE dbo.LoyaltyEarnings(
    RestaurantId int NOT NULL,OfferId int NOT NULL,OrderId bigint NOT NULL,CustomerId int NOT NULL,
    Quantity int NOT NULL CHECK(Quantity>0),
    EarnedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    PRIMARY KEY(OfferId,OrderId),
    FOREIGN KEY(RestaurantId,OfferId) REFERENCES dbo.LoyaltyOffers(RestaurantId,OfferId),
    FOREIGN KEY(RestaurantId,OrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId)
);
IF OBJECT_ID('dbo.LoyaltyCoupons','U') IS NULL
CREATE TABLE dbo.LoyaltyCoupons(
    CouponId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL,OfferId int NOT NULL,CustomerId int NOT NULL,
    RewardNumber int NOT NULL CHECK(RewardNumber>0),
    Code varchar(36) NOT NULL UNIQUE,
    Name nvarchar(120) NOT NULL,
    RewardKind varchar(12) NOT NULL CHECK(RewardKind IN ('FREE_ITEM','FIXED','PERCENT')),
    RewardItemId int NULL, RewardValue decimal(12,2) NOT NULL,
    MinimumSpend decimal(12,2) NOT NULL, ExpiresOn date NOT NULL,
    Status varchar(12) NOT NULL DEFAULT 'AVAILABLE' CHECK(Status IN ('AVAILABLE','RESERVED','REDEEMED')),
    EarnedOrderId bigint NULL, ReservedOrderId bigint NULL, RedeemedOrderId bigint NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),RedeemedAt datetime2(0) NULL,
    UNIQUE(RestaurantId,CouponId),UNIQUE(OfferId,CustomerId,RewardNumber),
    FOREIGN KEY(RestaurantId,OfferId) REFERENCES dbo.LoyaltyOffers(RestaurantId,OfferId),
    FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId),
    FOREIGN KEY(RestaurantId,EarnedOrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,RewardItemId) REFERENCES dbo.MenuItems(RestaurantId,MenuItemId),
    FOREIGN KEY(RestaurantId,ReservedOrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    FOREIGN KEY(RestaurantId,RedeemedOrderId) REFERENCES dbo.Orders(RestaurantId,OrderId),
    CHECK((Status='AVAILABLE' AND ReservedOrderId IS NULL AND RedeemedOrderId IS NULL) OR
          (Status='RESERVED' AND ReservedOrderId IS NOT NULL AND RedeemedOrderId IS NULL) OR
          (Status='REDEEMED' AND ReservedOrderId IS NULL AND RedeemedOrderId IS NOT NULL))
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyCoupons') AND name='UX_LoyaltyCoupon_Order')
CREATE UNIQUE INDEX UX_LoyaltyCoupon_Order ON dbo.LoyaltyCoupons(ReservedOrderId) WHERE ReservedOrderId IS NOT NULL;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyCoupons') AND name='UX_LoyaltyCoupon_RedeemedOrder')
CREATE UNIQUE INDEX UX_LoyaltyCoupon_RedeemedOrder ON dbo.LoyaltyCoupons(RedeemedOrderId) WHERE RedeemedOrderId IS NOT NULL;
IF COL_LENGTH('dbo.OrderItems','RewardCouponId') IS NULL
BEGIN
    ALTER TABLE dbo.OrderItems ADD RewardCouponId bigint NULL;
    ALTER TABLE dbo.OrderItems ADD CONSTRAINT FK_OrderItems_RewardCoupon
        FOREIGN KEY(RestaurantId,RewardCouponId) REFERENCES dbo.LoyaltyCoupons(RestaurantId,CouponId);
END;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyEarnings') AND name='IX_LoyaltyEarnings_Customer')
CREATE INDEX IX_LoyaltyEarnings_Customer ON dbo.LoyaltyEarnings(RestaurantId,CustomerId,OfferId) INCLUDE(Quantity);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyEarnings') AND name='IX_LoyaltyEarnings_Order')
CREATE INDEX IX_LoyaltyEarnings_Order ON dbo.LoyaltyEarnings(RestaurantId,OrderId) INCLUDE(Quantity,OfferId);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyCoupons') AND name='IX_LoyaltyCoupons_Customer')
CREATE INDEX IX_LoyaltyCoupons_Customer ON dbo.LoyaltyCoupons(RestaurantId,CustomerId,CouponId);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.LoyaltyCoupons') AND name='IX_LoyaltyCoupons_EarnedOrder')
CREATE INDEX IX_LoyaltyCoupons_EarnedOrder ON dbo.LoyaltyCoupons(RestaurantId,EarnedOrderId) WHERE EarnedOrderId IS NOT NULL;
COMMIT;
GO
