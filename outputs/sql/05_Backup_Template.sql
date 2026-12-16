/* OPTIONAL: edit the path, create the folder on the DELL, then execute.
   SQL Server's SERVICE ACCOUNT needs write permission there.
   File paths refer to the SQL Server machine, not the phone or SSMS client.
   Pick a new file name for each backup; no FORMAT or INIT overwrite is used.
   This is an on-demand backup, not a scheduled backup job.
*/
USE [master];
GO
DECLARE @BackupFile nvarchar(260)=N'C:\VRKappiKatteBackups\VR_Kappi_Katte_CHANGE_DATE.bak';
IF @BackupFile LIKE N'%CHANGE_DATE%'
    THROW 50201,'Choose a dated backup filename and create the backup directory first.',1;
BACKUP DATABASE [VR_Kappi_Katte] TO DISK=@BackupFile WITH COPY_ONLY,CHECKSUM,STATS=10;
RESTORE VERIFYONLY FROM DISK=@BackupFile WITH CHECKSUM;
GO
