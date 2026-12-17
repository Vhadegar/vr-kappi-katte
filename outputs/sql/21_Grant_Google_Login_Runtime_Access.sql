/* Optional: after script 20, for an existing least-privilege runtime user. */
USE [VR_Kappi_Katte];
GO
DECLARE @RuntimeUser sysname=N'REPLACE_WITH_EXISTING_RUNTIME_DATABASE_USER';
IF DATABASE_PRINCIPAL_ID(@RuntimeUser) IS NULL
    THROW 50403,'Set RuntimeUser to the actual existing application database user.',1;
DECLARE @Sql nvarchar(max)=
 N'GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.CustomerGoogleAccounts TO '+QUOTENAME(@RuntimeUser)+N';'+
 N'GRANT SELECT,INSERT,DELETE ON OBJECT::dbo.CustomerGoogleSessions TO '+QUOTENAME(@RuntimeUser)+N';'+
 N'GRANT SELECT,INSERT,UPDATE,DELETE ON OBJECT::dbo.CustomerGoogleNonces TO '+QUOTENAME(@RuntimeUser)+N';'+
 N'GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.CustomerLinkCodes TO '+QUOTENAME(@RuntimeUser)+N';';
EXEC sys.sp_executesql @Sql;
GO
