USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH('dbo.Orders','ServiceMode') IS NULL
    ALTER TABLE dbo.Orders ADD ServiceMode varchar(12) NOT NULL CONSTRAINT DF_Orders_ServiceMode DEFAULT 'TAKEAWAY'
        CONSTRAINT CK_Orders_ServiceMode CHECK(ServiceMode IN ('WALK_IN','TAKEAWAY'));
IF OBJECT_ID('dbo.CustomerOrderRequests','U') IS NULL
CREATE TABLE dbo.CustomerOrderRequests(
    RequestId uniqueidentifier PRIMARY KEY,RestaurantId int NOT NULL,CustomerId int NOT NULL,
    ClientRequestId uniqueidentifier NOT NULL,PayloadHash char(64) NOT NULL,Snapshot nvarchar(max) NOT NULL,
    Status varchar(12) NOT NULL DEFAULT 'SUBMITTED' CHECK(Status IN('SUBMITTED','ACCEPTED','REJECTED')),
    OrderId bigint NULL REFERENCES dbo.Orders(OrderId),Reason nvarchar(250) NOT NULL DEFAULT '',
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),ReviewedAt datetime2(0) NULL,
    ReviewedBy int NULL REFERENCES dbo.AppUsers(UserId),Version rowversion NOT NULL,
    FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId),
    UNIQUE(RestaurantId,CustomerId,ClientRequestId),CHECK(ISJSON(Snapshot)=1)
);
COMMIT;
GO
