@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto dependencies
set "VR_PYTHON="
for /d %%P in ("%LocalAppData%\Programs\Python\Python3*") do (
  if exist "%%~fP\python.exe" set "VR_PYTHON=%%~fP\python.exe"
)
if defined VR_PYTHON (
  "%VR_PYTHON%" -m venv .venv
) else (
  py -3 -m venv .venv
)
if errorlevel 1 goto failed
:dependencies
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or newer is required'"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
if not exist .env copy .env.example .env >nul
".venv\Scripts\python.exe" app.py --init-db
if errorlevel 1 goto failed
".venv\Scripts\python.exe" app.py --setup-accounts
if errorlevel 1 goto failed
echo.
echo Setup complete. Run START-VR-KAPPI-KATTE.bat, then open http://localhost:8092
echo Sign in as vr_admin and configure Monthly plan before taking new orders.
pause
exit /b 0
:failed
echo.
echo Setup failed. Read the error above. Check Python, SQL Server and ODBC Driver 17.
echo If needed, edit .env to match your Dell SQL Server instance, then rerun setup.
pause
exit /b 1
