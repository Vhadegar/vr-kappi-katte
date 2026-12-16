/* Existing Dell runtime user only, after script 12. No server privileges. */
USE [VR_Kappi_Katte];
GO
IF DATABASE_PRINCIPAL_ID(N'VR-AUTOMOBILE-S\VRServerAdmin') IS NOT NULL
BEGIN
    GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.Customers TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT INSERT ON OBJECT::dbo.Bills TO [VR-AUTOMOBILE-S\VRServerAdmin];
    GRANT INSERT ON OBJECT::dbo.Payments TO [VR-AUTOMOBILE-S\VRServerAdmin];
END;
GO
