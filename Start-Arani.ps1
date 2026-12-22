# Start Arani backend API server and UI development server

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$uv = Get-Command uv.exe -ErrorAction SilentlyContinue
if (-not $uv) { throw 'UV is required. Install UV, then run uv sync --locked from the Arani project root.' }
& $uv.Source sync --locked --project $root
if ($LASTEXITCODE -ne 0) { throw 'uv sync --locked failed; Arani was not started.' }

Write-Host "Starting Arani API and UI..." -ForegroundColor Cyan

# Start or reuse unified API server (api.app:app) on 127.0.0.1:8765
$apiProcess = $null
$existingApi = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if ($existingApi) {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/v1/health' -TimeoutSec 5
    if ($null -eq $health.model_initialized) {
        throw 'Port 8765 is serving a different backend. Stop the old listener before starting Arani.'
    }
    Write-Host "Reusing running Arani API server on http://127.0.0.1:8765..." -ForegroundColor Green
} else {
    Write-Host "Starting API server on http://127.0.0.1:8765..." -ForegroundColor Green
    $apiProcess = Start-Process -FilePath $uv.Source -ArgumentList @('run', '--locked', '--project', $root, 'python', 'run_api.py') -WorkingDirectory $root -PassThru -NoNewWindow
    Start-Sleep -Seconds 2
}

# Start UI dev server
Write-Host "Starting UI on http://127.0.0.1:5173..." -ForegroundColor Green
Push-Location desktop
npm run dev
Pop-Location

# Cleanup on exit
Write-Host "Cleaning up..." -ForegroundColor Yellow
if ($apiProcess) {
    Stop-Process -Id $apiProcess.Id -ErrorAction SilentlyContinue
}
Write-Host "Arani stopped." -ForegroundColor Gray
