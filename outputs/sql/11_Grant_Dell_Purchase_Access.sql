/* Run as database administrator after 10; existing runtime user only. */
USE [VR_Kappi_Katte];
GO
IF DATABASE_PRINCIPAL_ID(N'VR-AUTOMOBILE-S\VRServerAdmin') IS NOT NULL
BEGIN
    GRANT SELECT,INSERT ON OBJECT::dbo.PurchaseInvoices TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT SELECT,INSERT ON OBJECT::dbo.PurchaseLines TO [VR-AUTOMOBILE-S\VRServerAdmin];
END;
GO
