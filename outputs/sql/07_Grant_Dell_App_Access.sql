/* Run in SSMS as a database administrator AFTER schema scripts 01,02,03,06.
   Maps the EXISTING Windows login from error 916 into VR_Kappi_Katte.
   No server login, server role, schema-change or backup privileges are granted.
   Grants are limited to operations used by kk/db.py, security.py and service.py.
*/
USE [VR_Kappi_Katte];
GO
IF SUSER_ID(N'VR-AUTOMOBILE-S\VRServerAdmin') IS NULL
    THROW 50301,'The existing Dell Windows login was not found. Ask the SQL administrator to check its exact name.',1;
IF DATABASE_PRINCIPAL_ID(N'VR-AUTOMOBILE-S\VRServerAdmin') IS NULL
    CREATE USER [VR-AUTOMOBILE-S\VRServerAdmin] FOR LOGIN [VR-AUTOMOBILE-S\VRServerAdmin];
GO
GRANT CONNECT TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.Restaurants TO [VR-AUTOMOBILE-S\VRServerAdmin];
-- Required to take the restaurant update lock; the app does not change this ID.
GRANT UPDATE (RestaurantId) ON OBJECT::dbo.Restaurants TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.AppUsers TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,DELETE ON OBJECT::dbo.AppSessions TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.DiningTables TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.MenuItems TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.Orders TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,UPDATE,DELETE ON OBJECT::dbo.OrderItems TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT INSERT ON OBJECT::dbo.KitchenTickets TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT (TicketId) ON OBJECT::dbo.KitchenTickets TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT INSERT ON OBJECT::dbo.KitchenTicketItems TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.Bills TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.Payments TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.Plans TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.Subscriptions TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.SubscriptionPayments TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT INSERT ON OBJECT::dbo.AuditLog TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.vOrderTotals TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT SELECT ON OBJECT::dbo.vSubscriptionStatus TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT EXECUTE ON OBJECT::dbo.SettleOrder TO [VR-AUTOMOBILE-S\VRServerAdmin];
GRANT EXECUTE ON OBJECT::dbo.RecordSubscriptionRenewal TO [VR-AUTOMOBILE-S\VRServerAdmin];
GO
PRINT 'Runtime access granted for VR_Kappi_Katte only. Run --setup-accounts, then start the app.';
