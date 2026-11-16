# news-feed watchdog: restart the hidden collector if it is not running or has stopped logging.
# Run by Task Scheduler every 30 minutes. Writes a line to data\watchdog.log only when it acts.
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$log  = Join-Path $root 'data\collector.log'
$wlog = Join-Path $root 'data\watchdog.log'

function Write-W($msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" | Add-Content -Path $wlog -Encoding UTF8
}

$procs = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*news-feed*run.py*' })

$stale = $true
if (Test-Path $log) {
    $age = (Get-Date) - (Get-Item $log).LastWriteTime
    $stale = $age.TotalMinutes -gt 15
}

if ($procs.Count -gt 0 -and -not $stale) { exit 0 }

if ($procs.Count -gt 0 -and $stale) {
    Write-W "collector alive but log stale; stopping PIDs $($procs.ProcessId -join ',')"
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 3
}

Write-W "collector not running; restarting"
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'START_HIDDEN.ps1') | Out-Null
Write-W "restart issued"
