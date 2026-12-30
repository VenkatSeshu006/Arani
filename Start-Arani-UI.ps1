param(
    [switch]$Restart,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$desktop = Join-Path $root 'desktop'
$vite = Join-Path $desktop 'node_modules\vite\bin\vite.js'
$node = Get-Command node.exe -ErrorAction SilentlyContinue
$port = 5173

if (-not $node) {
    throw 'Node.js is required to run the Arani desktop preview.'
}
if (-not (Test-Path -LiteralPath $vite)) {
    throw 'Desktop dependencies are missing. Run: Push-Location desktop; npm ci; Pop-Location'
}

$existing = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    foreach ($connection in $existing) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($connection.OwningProcess)" -ErrorAction SilentlyContinue
        $isAraniPreview = $process -and
            $process.ExecutablePath -eq $node.Source -and
            $process.CommandLine -and
            $process.CommandLine.Contains($vite)

        if (-not $isAraniPreview) {
            throw "Port $port is already used by another process (PID $($connection.OwningProcess)); leaving it untouched."
        }
        if (-not $Restart) {
            if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$port" }
            return
        }

        Stop-Process -Id $connection.OwningProcess -Force
    }
    Start-Sleep -Milliseconds 500
}

$dataDirectory = Join-Path $root 'data'
New-Item -ItemType Directory -Path $dataDirectory -Force | Out-Null
$backendPidFile = Join-Path $dataDirectory 'arani-ui.pid'
$uv = Get-Command uv.exe -ErrorAction SilentlyContinue
if (-not $uv) { throw 'UV is required to run Arani. Install UV, then rerun this launcher.' }
Push-Location -LiteralPath $root
try {
    & $uv.Source sync --locked
    if ($LASTEXITCODE -ne 0) { throw 'uv sync --locked failed; Arani UI was not started.' }
} finally { Pop-Location }

$existingBackend = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if (-not $existingBackend) {
    $backend = Start-Process `
        -FilePath $uv.Source `
        -ArgumentList @(
            'run', '--locked', '--project', $root, 'python', '-m', 'uvicorn', 'api.app:app',
            '--host', '127.0.0.1', '--port', '8765',
            '--reload',
            '--reload-dir', 'api', '--reload-dir', 'core', '--reload-dir', 'agents',
            '--reload-dir', 'tools', '--reload-dir', 'memory', '--reload-dir', 'security',
            '--reload-dir', 'integrations', '--reload-dir', 'skills',
            '--reload-include', 'config.yaml'
        ) `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -PassThru
    Set-Content -LiteralPath $backendPidFile -Value $backend.Id -Encoding ascii
    $deadline = (Get-Date).AddSeconds(150)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        try {
            Invoke-WebRequest -Uri "http://127.0.0.1:8765/api/v1/health" -TimeoutSec 1 -UseBasicParsing | Out-Null
            break
        } catch { }
        if (-not (Get-Process -Id $backend.Id -ErrorAction SilentlyContinue)) {
            Remove-Item -LiteralPath $backendPidFile -Force -ErrorAction SilentlyContinue
            throw 'Arani UI backend exited before becoming ready.'
        }
    }
}

$health = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/v1/health' -TimeoutSec 5
if ($null -eq $health.model_initialized) {
    throw 'Port 8765 is serving a different backend. Stop the old listener before starting the Arani gateway.'
}

$pidFile = Join-Path $dataDirectory 'arani-desktop-ui.pid'
$server = Start-Process `
    -FilePath $node.Source `
    -ArgumentList @("`"$vite`"", '--host', '127.0.0.1', '--port', "$port", '--strictPort') `
    -WorkingDirectory $desktop `
    -WindowStyle Hidden `
    -PassThru
Set-Content -LiteralPath $pidFile -Value $server.Id -Encoding ascii
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    Start-Sleep -Milliseconds 250
    if (-not (Get-Process -Id $server.Id -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
        throw 'Arani desktop preview exited before becoming ready.'
    }
    try {
        Invoke-WebRequest -Uri "http://127.0.0.1:$port" -TimeoutSec 1 -UseBasicParsing | Out-Null
        Write-Host "Arani desktop preview is ready at http://127.0.0.1:$port"
        if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$port" }
        return
    } catch { }
}

Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
throw "Arani desktop preview did not start on 127.0.0.1:$port."
