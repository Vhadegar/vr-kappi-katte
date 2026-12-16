/* Optional, after script 18, for an existing least-privilege application user.
   Replace the placeholder. Run as schema administrator, not through the public app. */
USE [VR_Kappi_Katte];
GO
DECLARE @RuntimeUser sysname=N'REPLACE_WITH_EXISTING_RUNTIME_DATABASE_USER';
IF DATABASE_PRINCIPAL_ID(@RuntimeUser) IS NULL
    THROW 50402,'Set RuntimeUser to the existing application database user first.',1;
DECLARE @Sql nvarchar(max)=
 N'GRANT SELECT,INSERT,UPDATE,DELETE ON OBJECT::dbo.CustomerOtpChallenges TO '+QUOTENAME(@RuntimeUser)+N';'+
 N'GRANT SELECT,INSERT,DELETE ON OBJECT::dbo.CustomerSessions TO '+QUOTENAME(@RuntimeUser)+N';'+
 N'GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.OnlineCheckouts TO '+QUOTENAME(@RuntimeUser)+N';';
EXEC sys.sp_executesql @Sql;
GO
