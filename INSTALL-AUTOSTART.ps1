# Run once on the Dell from an Administrator PowerShell window.
# The password is passed to Windows Task Scheduler, never saved in this script or project.
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open PowerShell as Administrator, then run this script again.'
}
$taskName = 'VR Kappi Katte Billing'
$runner = Join-Path $PSScriptRoot 'RUN-AUTOMATIC.ps1'
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Run SETUP-DELL.bat first.' }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw 'VR Kappi Katte Billing task already exists. Use Task Scheduler to run or stop it; no duplicate task was installed.'
}
Write-Host ('Task will run as ' + $identity.Name + ', the account that must already have VR_Kappi_Katte SQL access.')
Write-Host 'Enter this Windows account password, NOT the VR Kappi Katte password or Windows Hello PIN.'
$securePassword = Read-Host 'Windows account password' -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $passwordText = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $runner + '"') -WorkingDirectory $PSScriptRoot
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay = 'PT45S'
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $taskName -Description 'VR Kappi Katte billing server: starts at boot without sign-in, retries after SQL/network startup delays.' -Action $action -Trigger $trigger -Settings $settings -User $identity.Name -Password $passwordText -RunLevel Limited | Out-Null
} finally {
    $passwordText = $null
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    $securePassword.Dispose()
}
Write-Host 'Installed. Close the old VR Kappi Katte app window with Ctrl+C before starting this task.'
Write-Host 'Then run: Start-ScheduledTask -TaskName "VR Kappi Katte Billing"'
Write-Host 'Do not also run START-WITH-EXISTING-TUNNEL.bat while the task is running.'
Write-Host 'Logs: data\logs\autostart.log'
Write-Host 'The existing shared Cloudflare connector must also run as an Automatic Windows service.'
Get-CimInstance Win32_Service | Where-Object { $_.Name -match 'cloudflared|MSSQL' } | Select-Object Name, State, StartMode | Format-Table -AutoSize
