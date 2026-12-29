USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
IF COL_LENGTH('dbo.LoyaltyOffers','IsDeleted') IS NULL
    ALTER TABLE dbo.LoyaltyOffers ADD IsDeleted bit NOT NULL CONSTRAINT DF_LoyaltyOffers_Deleted DEFAULT 0;
GO
