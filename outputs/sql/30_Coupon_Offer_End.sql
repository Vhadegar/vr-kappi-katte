/* Align unused coupon expiry with the offer end; no stamps or redeemed coupons are changed. */
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
UPDATE q SET ExpiresOn=f.EndsOn
FROM dbo.LoyaltyCoupons q JOIN dbo.LoyaltyOffers f ON f.OfferId=q.OfferId AND f.RestaurantId=q.RestaurantId
WHERE q.Status IN('AVAILABLE','RESERVED') AND q.ExpiresOn>f.EndsOn;
GO
