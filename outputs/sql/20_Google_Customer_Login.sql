/* Additive: stop cafe app and back up database. Existing loyalty CustomerIds stay unchanged. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.CustomerGoogleAccounts','U') IS NULL
CREATE TABLE dbo.CustomerGoogleAccounts(
    GoogleAccountId bigint IDENTITY PRIMARY KEY,
    RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    GoogleSubject varchar(255) NOT NULL,Email nvarchar(254) NOT NULL,DisplayName nvarchar(120) NOT NULL,
    CustomerId int NULL,LinkedPhone varchar(15) NULL,LinkedBy int NULL REFERENCES dbo.AppUsers(UserId),
    LinkedAt datetime2(0) NULL,CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    Version rowversion NOT NULL,
    UNIQUE(RestaurantId,GoogleSubject),UNIQUE(RestaurantId,GoogleAccountId),
    FOREIGN KEY(RestaurantId,CustomerId) REFERENCES dbo.Customers(RestaurantId,CustomerId),
    CHECK((CustomerId IS NULL AND LinkedPhone IS NULL) OR (CustomerId IS NOT NULL AND LinkedPhone IS NOT NULL))
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.CustomerGoogleAccounts') AND name='UX_Google_Customer')
CREATE UNIQUE INDEX UX_Google_Customer ON dbo.CustomerGoogleAccounts(RestaurantId,CustomerId) WHERE CustomerId IS NOT NULL;
IF OBJECT_ID('dbo.CustomerGoogleSessions','U') IS NULL
CREATE TABLE dbo.CustomerGoogleSessions(
    TokenHash char(64) PRIMARY KEY,RestaurantId int NOT NULL,GoogleAccountId bigint NOT NULL,
    ExpiresAt datetime2(0) NOT NULL,
    FOREIGN KEY(RestaurantId,GoogleAccountId) REFERENCES dbo.CustomerGoogleAccounts(RestaurantId,GoogleAccountId)
);
IF OBJECT_ID('dbo.CustomerGoogleNonces','U') IS NULL
CREATE TABLE dbo.CustomerGoogleNonces(
    NonceHash char(64) PRIMARY KEY,RestaurantId int NOT NULL REFERENCES dbo.Restaurants(RestaurantId),
    ExpiresAt datetime2(0) NOT NULL,Consumed bit NOT NULL DEFAULT 0,Attempts int NOT NULL DEFAULT 0,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),IpHash char(64) NOT NULL
);
IF OBJECT_ID('dbo.CustomerLinkCodes','U') IS NULL
CREATE TABLE dbo.CustomerLinkCodes(
    CodeHash char(64) PRIMARY KEY,RestaurantId int NOT NULL,GoogleAccountId bigint NOT NULL,
    CreatedAt datetime2(0) NOT NULL DEFAULT SYSUTCDATETIME(),ExpiresAt datetime2(0) NOT NULL,
    UsedAt datetime2(0) NULL,
    FOREIGN KEY(RestaurantId,GoogleAccountId) REFERENCES dbo.CustomerGoogleAccounts(RestaurantId,GoogleAccountId)
);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.CustomerLinkCodes') AND name='IX_CustomerLink_Account')
CREATE INDEX IX_CustomerLink_Account ON dbo.CustomerLinkCodes(RestaurantId,GoogleAccountId,CreatedAt);
COMMIT;
GO
