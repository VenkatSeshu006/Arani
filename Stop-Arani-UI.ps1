$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$pidFile = Join-Path $root 'data\arani-desktop-ui.pid'
$backendPidFile = Join-Path $root 'data\arani-ui.pid'

if (Test-Path -LiteralPath $pidFile) {
    $serverPid = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
    if ($process -and $process.CommandLine -and $process.CommandLine.Contains((Join-Path $root 'desktop\node_modules\vite\bin\vite.js'))) {
        Stop-Process -Id $serverPid -Force
        Write-Host 'Arani desktop preview stopped.'
    } else {
        Write-Host 'The recorded Arani desktop preview is not running; leaving other processes untouched.'
    }
    Remove-Item -LiteralPath $pidFile -Force
} else {
    Write-Host 'No Arani desktop preview PID file found.'
}

$stoppedBackend = $false
$candidatePids = @()
if (Test-Path -LiteralPath $backendPidFile) {
    $candidatePids += [int](Get-Content -LiteralPath $backendPidFile -Raw).Trim()
    Remove-Item -LiteralPath $backendPidFile -Force
}
# uv spawns a child python.exe that actually binds 8765; check the listener too.
$listeners = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
foreach ($conn in $listeners) {
    if ($conn.OwningProcess -and $candidatePids -notcontains [int]$conn.OwningProcess) {
        $candidatePids += [int]$conn.OwningProcess
    }
}
foreach ($backendPid in $candidatePids) {
    $backendProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $backendPid" -ErrorAction SilentlyContinue
    if ($backendProcess -and $backendProcess.CommandLine -and
        $backendProcess.CommandLine -match 'uvicorn (api\.app|ui\.server):app --host 127\.0\.0\.1 --port 8765\b') {
        Stop-Process -Id $backendPid -Force
        $stoppedBackend = $true
    }
}
if ($stoppedBackend) {
    Write-Host 'Arani UI backend stopped.'
} else {
    Write-Host 'No running Arani UI backend found; leaving other processes untouched.'
}
