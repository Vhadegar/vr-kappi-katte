USE [VR_Kappi_Katte];
GO
/* App must derive ActorId from its authenticated session, never a caller-supplied form.
   All order-editing procedures in the future app must first lock the parent Orders row
   with UPDLOCK,HOLDLOCK and bump its Version via UPDATE. Settlement uses that same lock.
*/
CREATE OR ALTER PROCEDURE dbo.SettleOrder
    @OrderId bigint,
    @ActorId int,
    @ExpectedVersion binary(8),
    @Method varchar(10),
    @RequestId uniqueidentifier,
    @Reference nvarchar(120)=NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRY
        BEGIN TRANSACTION;
        DECLARE @RestaurantId int,@Status varchar(12),@Version binary(8),@Role varchar(20);
        SELECT @RestaurantId=RestaurantId,@Status=Status,@Version=Version
        FROM dbo.Orders WITH(UPDLOCK,HOLDLOCK) WHERE OrderId=@OrderId;
        IF @RestaurantId IS NULL THROW 50001,'Order not found.',1;
        SELECT @Role=RoleCode FROM dbo.AppUsers WHERE UserId=@ActorId AND RestaurantId=@RestaurantId AND IsActive=1;
        IF @Role IS NULL OR @Role NOT IN('STAFF','OWNER','ADMIN') THROW 50002,'Not permitted.',1;

        -- Repeated successful requests return the same bill; no second payment.
        IF EXISTS(SELECT 1 FROM dbo.Payments p JOIN dbo.Bills b ON b.BillId=p.BillId WHERE p.RequestId=@RequestId)
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM dbo.Payments p JOIN dbo.Bills b ON b.BillId=p.BillId
                WHERE p.RequestId=@RequestId AND b.OrderId=@OrderId AND p.Method=@Method
                AND ISNULL(p.Reference,N'')=ISNULL(@Reference,N''))
                THROW 50003,'Payment request ID was already used for another request.',1;
            COMMIT;
            SELECT b.* FROM dbo.Bills b JOIN dbo.Payments p ON p.BillId=b.BillId WHERE p.RequestId=@RequestId;
            RETURN;
        END;
        IF @Status<>'OPEN' THROW 50004,'Order is already closed.',1;
        IF @ExpectedVersion IS NULL OR @Version<>@ExpectedVersion THROW 50005,'Order changed. Refresh before payment.',1;
        IF @Method NOT IN('CASH','UPI','CARD') OR @Method IS NULL THROW 50006,'Invalid payment method.',1;
        IF @RequestId IS NULL THROW 50007,'Payment request ID is required.',1;
        IF NOT EXISTS(SELECT 1 FROM dbo.OrderItems WHERE OrderId=@OrderId) THROW 50008,'Cannot settle an empty order.',1;
        DECLARE @Subtotal decimal(14,2),@Discount decimal(14,2),@Tax decimal(14,2),@Total decimal(14,2);
        SELECT @Subtotal=Subtotal,@Discount=Discount,@Tax=TaxTotal,@Total=GrandTotal FROM dbo.vOrderTotals WHERE OrderId=@OrderId;
        IF @Discount>@Subtotal OR @Total<0 THROW 50009,'Invalid order discount or total.',1;
        INSERT dbo.Bills(RestaurantId,OrderId,Subtotal,Discount,TaxTotal,GrandTotal,IssuedBy)
        VALUES(@RestaurantId,@OrderId,@Subtotal,@Discount,@Tax,@Total,@ActorId);
        DECLARE @BillId bigint=CONVERT(bigint,SCOPE_IDENTITY());
        INSERT dbo.Payments(BillId,Method,Amount,Reference,RequestId) VALUES(@BillId,@Method,@Total,@Reference,@RequestId);
        UPDATE dbo.Orders SET Status='PAID',ClosedAt=SYSUTCDATETIME(),ClosedBy=@ActorId WHERE OrderId=@OrderId;
        INSERT dbo.AuditLog(RestaurantId,ActorId,Action,EntityType,EntityId,Detail)
        VALUES(@RestaurantId,@ActorId,'SETTLE_ORDER','ORDER',@OrderId,CONCAT(N'BillId=',@BillId,N'; method=',@Method));
        COMMIT;
        SELECT * FROM dbo.Bills WHERE BillId=@BillId;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT>0 ROLLBACK;
        THROW;
    END CATCH;
END;
GO
CREATE OR ALTER PROCEDURE dbo.RecordSubscriptionRenewal
    @SubscriptionId int,
    @AdminId int,
    @Amount decimal(12,2),
    @PeriodEnd date,
    @Method varchar(20),
    @RequestId uniqueidentifier,
    @Reference nvarchar(120)=NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    BEGIN TRY
        BEGIN TRANSACTION;
        DECLARE @RestaurantId int,@OldEnd date;
        SELECT @RestaurantId=RestaurantId,@OldEnd=PaidThrough FROM dbo.Subscriptions WITH(UPDLOCK,HOLDLOCK) WHERE SubscriptionId=@SubscriptionId;
        IF @RestaurantId IS NULL THROW 50101,'Subscription not found.',1;
        IF NOT EXISTS(SELECT 1 FROM dbo.AppUsers WHERE UserId=@AdminId AND RestaurantId=@RestaurantId AND RoleCode='ADMIN' AND IsActive=1)
            THROW 50102,'Only the application administrator may record renewals.',1;
        IF EXISTS(SELECT 1 FROM dbo.SubscriptionPayments WHERE RequestId=@RequestId)
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM dbo.SubscriptionPayments WHERE RequestId=@RequestId AND SubscriptionId=@SubscriptionId
                AND Amount=@Amount AND PeriodEnd=@PeriodEnd AND Method=@Method AND ISNULL(Reference,N'')=ISNULL(@Reference,N''))
                THROW 50103,'Request ID already used for another renewal.',1;
            COMMIT;
            SELECT * FROM dbo.vSubscriptionStatus WHERE SubscriptionId=@SubscriptionId;
            RETURN;
        END;
        IF @PeriodEnd IS NULL OR @PeriodEnd<=@OldEnd THROW 50104,'Renewal must extend the paid-through date.',1;
        IF @Amount IS NULL OR @Amount<=0 OR @Method IS NULL OR @Method NOT IN('CASH','UPI','CARD','BANK') OR @RequestId IS NULL
            THROW 50105,'Check payment amount, method and request ID.',1;
        INSERT dbo.SubscriptionPayments(SubscriptionId,Amount,PeriodStart,PeriodEnd,Method,Reference,RecordedBy,RequestId)
        VALUES(@SubscriptionId,@Amount,DATEADD(day,1,@OldEnd),@PeriodEnd,@Method,@Reference,@AdminId,@RequestId);
        UPDATE dbo.Subscriptions SET PaidThrough=@PeriodEnd WHERE SubscriptionId=@SubscriptionId;
        INSERT dbo.AuditLog(RestaurantId,ActorId,Action,EntityType,EntityId,Detail)
        VALUES(@RestaurantId,@AdminId,'RENEW_SUBSCRIPTION','SUBSCRIPTION',@SubscriptionId,CONCAT(N'Paid through ',CONVERT(nvarchar(10),@PeriodEnd,23)));
        COMMIT;
        SELECT * FROM dbo.vSubscriptionStatus WHERE SubscriptionId=@SubscriptionId;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT>0 ROLLBACK;
        THROW;
    END CATCH;
END;
GO
