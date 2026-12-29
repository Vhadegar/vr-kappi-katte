USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
IF COL_LENGTH('dbo.Orders','LoyaltyOfferId') IS NULL
BEGIN
    ALTER TABLE dbo.Orders ADD LoyaltyOfferId int NULL;
    ALTER TABLE dbo.Orders ADD CONSTRAINT FK_Orders_LoyaltyOffer FOREIGN KEY(RestaurantId,LoyaltyOfferId)
        REFERENCES dbo.LoyaltyOffers(RestaurantId,OfferId);
END;
GO
