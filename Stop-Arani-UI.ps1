$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$pidFile = Join-Path $root 'data\arani-desktop-ui.pid'
$backendPidFile = Join-Path $root 'data\arani-ui.pid'
if (-not (Test-Path -LiteralPath $pidFile)) {
    Write-Host 'No Arani desktop preview PID file found. If it was started in a terminal, stop it with Ctrl+C there.'
    return
}

$serverPid = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
$process = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
if ($process -and $process.CommandLine -and $process.CommandLine.Contains((Join-Path $root 'desktop\node_modules\vite\bin\vite.js'))) {
    Stop-Process -Id $serverPid -Force
    Write-Host 'Arani desktop preview stopped.'
} else {
    Write-Host 'The recorded Arani desktop preview is not running; leaving other processes untouched.'
}
Remove-Item -LiteralPath $pidFile -Force

if (Test-Path -LiteralPath $backendPidFile) {
    $backendPid = [int](Get-Content -LiteralPath $backendPidFile -Raw).Trim()
    $backendProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $backendPid" -ErrorAction SilentlyContinue
    if ($backendProcess -and $backendProcess.CommandLine -and
        $backendProcess.CommandLine -match 'uvicorn (api\.app|ui\.server):app --host 127\.0\.0\.1 --port 8765\b') {
        Stop-Process -Id $backendPid -Force
        Write-Host 'Arani UI backend stopped.'
    } else {
        Write-Host 'The recorded Arani UI backend is not running; leaving other processes untouched.'
    }
    Remove-Item -LiteralPath $backendPidFile -Force
}
