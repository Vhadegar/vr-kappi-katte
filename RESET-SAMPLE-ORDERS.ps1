# Explicit shop-opening maintenance. Clears confirmed sample orders/payments/rewards.
# Does not alter menu, customers/Google links, accounts, offers, purchases or opening stock.
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$resetPython=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if(-not (Test-Path -LiteralPath $resetPython)){throw 'Run SETUP-DELL.bat first.'}
$taskName='VR Kappi Katte Billing'
$task=Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if($task){
    $workingDirectory=$task.Actions[0].WorkingDirectory
    if([string]::IsNullOrWhiteSpace($workingDirectory) -or
       -not [string]::Equals([IO.Path]::GetFullPath($workingDirectory).TrimEnd([char]92),[IO.Path]::GetFullPath($PSScriptRoot).TrimEnd([char]92),[StringComparison]::OrdinalIgnoreCase)){
        throw 'This folder differs from the cafe task working directory. Run reset from the actual cafe folder.'
    }
    Stop-ScheduledTask -TaskName $taskName
}
# Task Scheduler can leave a Python child running. Stop only this checkout's known app.
$listeners=Get-NetTCPConnection -LocalPort 8096 -State Listen -ErrorAction SilentlyContinue
foreach($ownerId in @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)){
    $server=Get-CimInstance Win32_Process -Filter ('ProcessId='+$ownerId)
    if(-not [string]::Equals($server.ExecutablePath,$resetPython,[StringComparison]::OrdinalIgnoreCase) -or
       $server.CommandLine -notmatch 'app[.]py'){
        throw 'Port 8096 belongs to a different process. No reset ran; inspect the listener before continuing.'
    }
    Stop-Process -Id $ownerId
    Wait-Process -Id $ownerId -Timeout 10 -ErrorAction SilentlyContinue
}
Write-Host 'Backing up SQL, verifying the backup, then resetting sample orders and rewards...'
& $resetPython (Join-Path $PSScriptRoot 'scripts\reset_sample_orders.py') --execute
if($LASTEXITCODE -ne 0){throw 'Reset did not complete. Read the error. Cafe remains stopped.'}
if($task){Start-ScheduledTask -TaskName $taskName}
Write-Host 'Reset complete. Order and bill numbering start at 1. Sign in again and refresh each browser.'
if(-not $task){Write-Host 'Start START-VR-KAPPI-KATTE.bat once to bring the cafe online.'}
