/* Run as database administrator AFTER 08. No login, user or server-role is created.
   Grants only finance/inventory operations used by this application.
*/
USE [VR_Kappi_Katte];
GO
IF DATABASE_PRINCIPAL_ID(N'VR-AUTOMOBILE-S\VRServerAdmin') IS NOT NULL
BEGIN
    GRANT SELECT,INSERT ON OBJECT::dbo.FinanceRequests TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.CashOpenings TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT ON OBJECT::dbo.CashMovements TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.Expenses TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT ON OBJECT::dbo.ExpensePayments TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.StockItems TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT,DELETE ON OBJECT::dbo.RecipeIngredients TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT ON OBJECT::dbo.StockMovements TO [VR-AUTOMOBILE-S\VRServerAdmin];
END;
GO
