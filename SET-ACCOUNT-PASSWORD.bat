@echo off
setlocal
cd /d "%~dp0"
set "VR_ACCOUNT="
set /p "VR_ACCOUNT=Username (vr_owner, vr_staff or vr_admin): "
if /i "%VR_ACCOUNT%"=="vr_owner" goto reset
if /i "%VR_ACCOUNT%"=="vr_staff" goto reset
if /i "%VR_ACCOUNT%"=="vr_admin" goto reset
echo Choose one of the three starter usernames.
pause
exit /b 1
:reset
call RUN.bat --set-password %VR_ACCOUNT%
pause
