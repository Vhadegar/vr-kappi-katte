$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Run SETUP-DELL.bat first.' }
$logDirectory = Join-Path $PSScriptRoot 'data\logs'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$logPath = Join-Path $logDirectory 'autostart.log'
# One scheduled task instance supervises the app. SQL/network startup delays are retried.
while ($true) {
    if ((Test-Path -LiteralPath $logPath) -and (Get-Item -LiteralPath $logPath).Length -gt 10MB) {
        Move-Item -LiteralPath $logPath -Destination ($logPath + '.previous') -Force
    }
    Add-Content -LiteralPath $logPath -Value ("`r`nStarting VR Kappi Katte: " + (Get-Date).ToString('s'))
    $ErrorActionPreference = 'Continue'
    & $pythonPath -u app.py --host 127.0.0.1 --port 8092 >> $logPath 2>&1
    $appExitCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Add-Content -LiteralPath $logPath -Value ("App exited with code $appExitCode. Retrying in 30 seconds.")
    Start-Sleep -Seconds 30
}
