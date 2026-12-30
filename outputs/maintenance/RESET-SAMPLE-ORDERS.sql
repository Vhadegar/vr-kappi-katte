/* Maintenance only. NEVER add to automatic setup migrations.
   All sales/payments/rewards must be confirmed sample data. Stop the cafe first.
   Default: preview. The dedicated reset runner sets ExecuteReset after user authorisation. */
USE [VR_Kappi_Katte];
GO
SET NOCOUNT ON;
SET XACT_ABORT ON;
DECLARE @ExecuteReset bit = 0;
DECLARE @CreateVerifiedBackup bit = 1;
DECLARE @Database sysname=DB_NAME(),@BackupDirectory nvarchar(4000),@BackupPath nvarchar(4000);
IF @Database<>N'VR_Kappi_Katte' AND @Database NOT LIKE N'VR[_]Kappi[_]Katte[_]Test[_]%'
    THROW 50501,'Wrong database. Only Kaapi Katte or an isolated cafe test database is allowed.',1;
IF (SELECT COUNT(*) FROM dbo.Restaurants)<>1
    THROW 50502,'This reset requires a single cafe in this database. No data changed.',1;

SELECT N'PREVIEW' AS Stage,
    (SELECT COUNT_BIG(*) FROM dbo.Orders) AS Orders,
    (SELECT COUNT_BIG(*) FROM dbo.Bills) AS Bills,
    (SELECT COUNT_BIG(*) FROM dbo.Payments) AS OrderPayments,
    (SELECT COUNT_BIG(*) FROM dbo.LoyaltyEarnings) AS EarningRows,
    (SELECT COUNT_BIG(*) FROM dbo.LoyaltyCoupons) AS Coupons,
    (SELECT COUNT_BIG(*) FROM dbo.CustomerOrderRequests) AS MobileRequests,
    (SELECT COUNT_BIG(*) FROM dbo.OnlineCheckouts) AS GatewayCheckouts,
    (SELECT COUNT_BIG(*) FROM dbo.StockMovements WHERE OrderId IS NOT NULL) AS OrderStockMovements;
IF @ExecuteReset=0
BEGIN
    SELECT N'Preview only. No data changed. Use the authorised RESET-SAMPLE-ORDERS runner to execute.' AS Message;
    RETURN;
END;
/* Even pending live gateway orders could still capture money. Never silently erase them. */
IF EXISTS(SELECT 1 FROM dbo.OnlineCheckouts WHERE GatewayMode='live')
    THROW 50503,'Live payment gateway records exist. Reset refused; review them separately.',1;
IF EXISTS(SELECT 1 FROM dbo.StockMovements WHERE OrderId IS NOT NULL AND Kind<>'RECIPE')
    THROW 50504,'Non-recipe stock records reference orders. Review before resetting.',1;
IF @CreateVerifiedBackup=0 AND @Database NOT LIKE N'VR[_]Kappi[_]Katte[_]Test[_]%'
    THROW 50505,'A verified backup is required for the cafe database.',1;
IF @CreateVerifiedBackup=1
BEGIN
    SET @BackupDirectory=CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultBackupPath'));
    IF NULLIF(@BackupDirectory,N'') IS NULL
        THROW 50506,'SQL Server default backup directory is unavailable. No data changed.',1;
    SET @BackupPath=@BackupDirectory+CASE WHEN RIGHT(@BackupDirectory,1) IN(N'\',N'/') THEN N'' ELSE N'\' END
        +@Database+N'_BeforeShopOpening_'+REPLACE(CONVERT(nvarchar(36),NEWID()),N'-',N'')+N'.bak';
    BACKUP DATABASE @Database TO DISK=@BackupPath WITH COPY_ONLY,CHECKSUM;
    RESTORE VERIFYONLY FROM DISK=@BackupPath WITH CHECKSUM;
    SELECT @BackupPath AS VerifiedBackup;
END;

BEGIN TRY
    BEGIN TRANSACTION;
    DECLARE @Rid int,@OrderCount bigint,@PaymentCount bigint,@CouponCount bigint,@StockCount bigint;
    SELECT @Rid=RestaurantId FROM dbo.Restaurants WITH(TABLOCKX,HOLDLOCK);
    IF EXISTS(SELECT 1 FROM dbo.OnlineCheckouts WITH(UPDLOCK,HOLDLOCK) WHERE GatewayMode='live')
        THROW 50503,'Live payment records appeared. Reset cancelled.',1;
    SELECT @OrderCount=COUNT_BIG(*) FROM dbo.Orders;
    SELECT @PaymentCount=COUNT_BIG(*) FROM dbo.Payments;
    SELECT @CouponCount=COUNT_BIG(*) FROM dbo.LoyaltyCoupons;
    SELECT @StockCount=COUNT_BIG(*) FROM dbo.StockMovements WHERE OrderId IS NOT NULL;

    DELETE FROM dbo.CustomerOrderRequests;
    DELETE FROM dbo.OnlineCheckouts;
    DELETE FROM dbo.KitchenTicketItems;
    DELETE FROM dbo.KitchenTickets;
    /* Break the OrderItems -> Coupons -> Orders cycle without disabling any FK. */
    UPDATE dbo.OrderItems SET RewardCouponId=NULL WHERE RewardCouponId IS NOT NULL;
    DELETE FROM dbo.LoyaltyCoupons;
    DELETE FROM dbo.LoyaltyEarnings;
    /* Removing sample recipe deductions restores the stock ledger's pre-order balance. */
    DELETE FROM dbo.StockMovements WHERE OrderId IS NOT NULL AND Kind='RECIPE';
    DELETE FROM dbo.Payments;
    DELETE FROM dbo.Bills;
    DELETE FROM dbo.OrderItems;
    DELETE FROM dbo.Orders;

    /* SuccessfulNumber is derived from remaining orders and therefore starts at 1.
       Internal OrderIds deliberately continue, avoiding stale request/audit ID reuse.
       BillNumber is computed from BillId, so only the empty bill identity is reseeded. */

    /* Clear browser sessions and unfinished login/link codes, not accounts or permanent links. */
    DELETE FROM dbo.AppSessions;
    DELETE FROM dbo.CustomerGoogleSessions;
    DELETE FROM dbo.CustomerGoogleNonces;
    DELETE FROM dbo.CustomerLinkCodes;
    DELETE FROM dbo.CustomerSessions;
    DELETE FROM dbo.CustomerOtpChallenges;

    INSERT dbo.AuditLog(RestaurantId,ActorId,Action,EntityType,Detail)
    VALUES(@Rid,NULL,'RESET_SAMPLE_ORDERS','MAINTENANCE',
        (SELECT @OrderCount AS sample_orders_removed,@PaymentCount AS sample_payments_removed,
                @CouponCount AS sample_coupons_removed,@StockCount AS order_stock_movements_removed,
                @BackupPath AS verified_backup,1 AS next_visible_order,1 AS next_bill
         FOR JSON PATH,WITHOUT_ARRAY_WRAPPER));
    IF EXISTS(SELECT 1 FROM sys.identity_columns WHERE object_id=OBJECT_ID('dbo.Bills') AND last_value IS NOT NULL)
        DBCC CHECKIDENT('dbo.Bills',RESEED,0) WITH NO_INFOMSGS;
    COMMIT TRANSACTION;
    SELECT N'RESET COMPLETE' AS Stage,1 AS NextVisibleOrder,N'KK00000001' AS NextBill,
        @BackupPath AS VerifiedBackup,
        (SELECT COUNT_BIG(*) FROM dbo.Orders) AS RemainingOrders,
        (SELECT COUNT_BIG(*) FROM dbo.LoyaltyCoupons) AS RemainingCoupons;
END TRY
BEGIN CATCH
    IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
