/* Safe to rerun: inserts missing starter records only.
   No passwords, live subscriptions, or paid renewals are created.
*/
USE [VR_Kappi_Katte];
GO
SET XACT_ABORT ON;
BEGIN TRANSACTION;
INSERT dbo.AppRoles(RoleCode,Description)
SELECT v.Code,v.Description FROM (VALUES
('STAFF',N'Take orders, send kitchen tickets, view open bills and record payments.'),
('OWNER',N'Restaurant administration, reports, menu, discounts and cancellations.'),
('ADMIN',N'Application provider: manage monthly plans and subscriptions.')) v(Code,Description)
WHERE NOT EXISTS(SELECT 1 FROM dbo.AppRoles r WHERE r.RoleCode=v.Code);

DECLARE @RestaurantId int;
SELECT TOP(1) @RestaurantId=RestaurantId FROM dbo.Restaurants WHERE Name IN (N'VR Kappi Katte',N'Kaapi Katte') ORDER BY RestaurantId;
IF @RestaurantId IS NULL
BEGIN
    INSERT dbo.Restaurants(Name) VALUES(N'Kaapi Katte');
    SET @RestaurantId=CONVERT(int,SCOPE_IDENTITY());
END;

INSERT dbo.AppUsers(RestaurantId,Username,DisplayName,RoleCode)
SELECT @RestaurantId,v.Username,v.DisplayName,v.RoleCode FROM (VALUES
(N'vr_owner',N'Kaapi Katte Owner','OWNER'),
(N'vr_staff',N'Kaapi Katte Staff','STAFF'),
(N'vr_admin',N'Application Administrator','ADMIN')) v(Username,DisplayName,RoleCode)
WHERE NOT EXISTS(SELECT 1 FROM dbo.AppUsers u WHERE u.Username=v.Username);

;WITH Numbers AS(SELECT 1 AS n UNION ALL SELECT n+1 FROM Numbers WHERE n<12)
INSERT dbo.DiningTables(RestaurantId,TableNumber,Label)
SELECT @RestaurantId,n,CONCAT(N'Table ',n) FROM Numbers
WHERE NOT EXISTS(SELECT 1 FROM dbo.DiningTables t WHERE t.RestaurantId=@RestaurantId AND t.TableNumber=n);

INSERT dbo.MenuCategories(CategoryCode,Name)
SELECT v.Code,v.Name FROM (VALUES('VEG',N'Veg'),('NON_VEG',N'Non-veg'),('ALCOHOL',N'Alcohol'),('BEVERAGES',N'Beverages')) v(Code,Name)
WHERE NOT EXISTS(SELECT 1 FROM dbo.MenuCategories c WHERE c.CategoryCode=v.Code);

-- Samples are unavailable by default. Owner must confirm prices/taxes before enabling.
INSERT dbo.MenuItems(RestaurantId,CategoryCode,Name,Unit,Price,TaxRate,IsAvailable)
SELECT @RestaurantId,v.Category,v.Name,v.Unit,v.Price,0,0 FROM (VALUES
('BEVERAGES',N'Filter Coffee',N'cup',CONVERT(decimal(12,2),25)),
('BEVERAGES',N'Tea',N'cup',15),('BEVERAGES',N'Badam Milk',N'glass',35),
('BEVERAGES',N'Mineral Water',N'bottle',20),
('VEG',N'Idli',N'plate',40),('VEG',N'Masala Dosa',N'plate',60),
('VEG',N'Vada',N'piece',20),('VEG',N'Khara Bath',N'plate',35),
('VEG',N'Kesari Bath',N'plate',35)) v(Category,Name,Unit,Price)
WHERE NOT EXISTS(SELECT 1 FROM dbo.MenuItems i WHERE i.RestaurantId=@RestaurantId AND i.Name=v.Name AND i.Unit=v.Unit);

-- Suggested business prices only. Modify before agreeing a subscription with the owner.
IF NOT EXISTS(SELECT 1 FROM dbo.Plans WHERE PlanCode='STANDARD_MONTHLY')
INSERT dbo.Plans(PlanCode,Name,MonthlyFee,SetupFee,GraceDays)
VALUES('STANDARD_MONTHLY',N'VR Kappi Katte Standard',999,3000,7);
COMMIT;
GO
SELECT RestaurantId,Name FROM dbo.Restaurants;
SELECT Username,RoleCode,IsActive FROM dbo.AppUsers;
SELECT PlanCode,MonthlyFee,SetupFee,GraceDays FROM dbo.Plans;
PRINT 'Users are disabled until passwords are securely provisioned by the application.';
