param([switch]$Build, [switch]$ClientOnly)
$ErrorActionPreference = 'Stop'
$project = Join-Path $PSScriptRoot 'native\arani-desktop'
$exe = Join-Path $project 'target\release\arani-desktop.exe'
if ($Build -or !(Test-Path -LiteralPath $exe)) {
    $cargoArgs = @('build', '--release', '--locked', '--manifest-path', (Join-Path $project 'Cargo.toml'))
    if ((Get-Command rustup -ErrorAction SilentlyContinue) -and
        (rustup toolchain list | Select-String '^stable-x86_64-pc-windows-gnu')) {
        $cargoArgs = @('+stable-gnu') + $cargoArgs
    }
    & cargo @cargoArgs
    if ($LASTEXITCODE -ne 0) { throw 'Native desktop build failed.' }
}

if (!$ClientOnly) {
    $url = 'http://127.0.0.1:8765/api/v1/health'
    $listener = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    if (!$listener) {
        $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
        if (!(Test-Path -LiteralPath $python)) {
            throw 'Run uv sync --locked in Arani to install the gateway environment.'
        }
        $server = Start-Process -FilePath $python -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -ArgumentList @(
            '-m','uvicorn','api.app:app','--host','127.0.0.1','--port','8765'
        )
        Write-Host "Started shared Arani gateway (PID $($server.Id)). It stays available after the desktop closes."
        $deadline = (Get-Date).AddSeconds(90)
        do {
            if ($server.HasExited) { throw 'Gateway exited during startup. Check the Arani Python environment.' }
            try {
                $health = Invoke-RestMethod -Uri $url -TimeoutSec 2 -MaximumRedirection 0
                break
            } catch { Start-Sleep -Milliseconds 400 }
        } while ((Get-Date) -lt $deadline)
    } else {
        $health = Invoke-RestMethod -Uri $url -TimeoutSec 5 -MaximumRedirection 0
    }
    if ($health.status -ne 'healthy' -or $null -eq $health.model_initialized) {
        throw 'Arani gateway unavailable or unexpected service on port 8765.'
    }
}
Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot
