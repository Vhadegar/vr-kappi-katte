@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run SETUP-DELL.bat once before starting the app.
  exit /b 1
)
".venv\Scripts\python.exe" app.py %*
exit /b %errorlevel%
