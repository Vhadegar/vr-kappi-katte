/* Optional for an existing least-privilege runtime database user, after script 22. */
USE [VR_Kappi_Katte];
GO
DECLARE @RuntimeUser sysname=N'REPLACE_WITH_EXISTING_RUNTIME_DATABASE_USER';
IF DATABASE_PRINCIPAL_ID(@RuntimeUser) IS NULL
    THROW 50404,'Set RuntimeUser to the actual existing application database user.',1;
DECLARE @Sql nvarchar(max)=N'GRANT SELECT,INSERT,UPDATE ON OBJECT::dbo.CustomerOrderRequests TO '+QUOTENAME(@RuntimeUser)+N';';
EXEC sys.sp_executesql @Sql;
GO
