@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Install the project dependencies first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m kk.fixed_https --app-only --hostname kappikatte.example.com
pause
