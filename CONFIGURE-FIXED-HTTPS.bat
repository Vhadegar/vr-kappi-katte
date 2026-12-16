@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run SETUP-DELL.bat or install the project dependencies first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m kk.fixed_https --configure %*
pause
