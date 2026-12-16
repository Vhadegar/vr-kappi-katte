@echo off
cd /d "%~dp0"
echo Starting for the trusted local network. Do not expose port 8096 to the internet.
call RUN.bat --host 0.0.0.0
pause
