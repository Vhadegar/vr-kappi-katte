# Read-only diagnostics. Does not restart, kill, install or change any application.
$ErrorActionPreference='Stop'
Write-Host ('This checkout: '+$PSScriptRoot)
git -C $PSScriptRoot log -1 --format='%h %s'
$task=Get-ScheduledTask -TaskName 'VR Kappi Katte Billing' -ErrorAction SilentlyContinue
if($task){$task.Actions | Select-Object Execute,Arguments,WorkingDirectory | Format-List}
else{Write-Host 'Cafe scheduled task not found.'}
$listeners=Get-NetTCPConnection -LocalPort 8096 -State Listen -ErrorAction SilentlyContinue
foreach($listener in $listeners){
    Get-CimInstance Win32_Process -Filter ('ProcessId='+$listener.OwningProcess) |
        Select-Object ProcessId,ExecutablePath,CommandLine | Format-List
}
if(-not $listeners){Write-Host 'No process is listening on cafe port 8096.'}
try{
    Invoke-RestMethod -Uri 'http://127.0.0.1:8096/api/build' -TimeoutSec 5 | ConvertTo-Json -Depth 3
}catch{Write-Host 'Build endpoint unavailable. This may be an older app, or the cafe server is stopped.'}
Write-Host 'The task WorkingDirectory and listening Python executable should belong to the checkout you updated.'
