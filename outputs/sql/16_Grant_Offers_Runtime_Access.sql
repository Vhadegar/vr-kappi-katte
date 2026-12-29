/* Optional: only for a least-privilege runtime account, after script 15.
   Replace the placeholder with its existing DATABASE user name from SSMS.
   SETUP-DELL run as a database owner does not need this script. */
USE [VR_Kappi_Katte];
GO
DECLARE @RuntimeUser sysname=N'REPLACE_WITH_EXISTING_RUNTIME_DATABASE_USER';
IF DATABASE_PRINCIPAL_ID(@RuntimeUser) IS NULL
    THROW 50401,'Set RuntimeUser to the existing application database user first.',1;
DECLARE @Grants nvarchar(max)=
    N'GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.LoyaltyOffers TO '+QUOTENAME(@RuntimeUser)+N';'+
    N'GRANT SELECT,INSERT,DELETE ON OBJECT::dbo.LoyaltyOfferItems TO '+QUOTENAME(@RuntimeUser)+N';'+
    N'GRANT SELECT,INSERT ON OBJECT::dbo.LoyaltyEarnings TO '+QUOTENAME(@RuntimeUser)+N';'+
    N'GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.LoyaltyCoupons TO '+QUOTENAME(@RuntimeUser)+N';';
EXEC sys.sp_executesql @Grants;
GO
