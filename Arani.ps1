param(
    [Parameter(Position = 0)]
    [string]$Command = 'chat',
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'

$araniRootFile = Join-Path $PSScriptRoot 'arani-root.txt'
$araniRoot = $PSScriptRoot
if (Test-Path -LiteralPath $araniRootFile) {
    $configuredRoot = (Get-Content -LiteralPath $araniRootFile -Raw).Trim()
    if ($configuredRoot) {
        $araniRoot = $configuredRoot
    }
}

if (-not (Test-Path -LiteralPath (Join-Path $araniRoot 'Start-Arani-UI.ps1'))) {
    throw "Arani checkout not found at '$araniRoot'. Rerun Install-Arani-Command.ps1 from the Arani repository."
}

function Show-AraniUsage {
    Write-Host @'
Arani terminal commands

  arani                  Start the interactive Arani terminal assistant (default)
  arani chat             Start the interactive Arani terminal assistant
  arani ui [-NoBrowser]  Start the Arani UI and its local backend
  arani start            Alias for 'arani ui'
  arani stop             Stop the Arani UI and its local backend
  arani help             Show this help

Install the global command by running .\Install-Arani-Command.ps1 in the Arani checkout.
'@
}

switch ($Command.Trim().ToLowerInvariant()) {
    { $_ -in @('help', '-h', '--help', '/h', '/?') } {
        Show-AraniUsage
        break
    }
    { $_ -in @('ui', 'start') } {
        $startScript = Join-Path $araniRoot 'Start-Arani-UI.ps1'
        if ($NoBrowser) {
            & $startScript -NoBrowser
        } else {
            & $startScript
        }
        break
    }
    'stop' {
        & (Join-Path $araniRoot 'Stop-Arani-UI.ps1')
        break
    }
    'chat' {
        $uv = Get-Command uv.exe -ErrorAction SilentlyContinue
        if (-not $uv) { throw 'UV is required. Install UV, then run uv sync --locked from the Arani project root.' }

        Push-Location -LiteralPath $araniRoot
        try {
            & $uv.Source sync --locked --project $araniRoot
            if ($LASTEXITCODE -ne 0) { throw 'uv sync --locked failed; Arani chat was not started.' }
            & $uv.Source run --locked --project $araniRoot python arani.py
            $chatExitCode = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        if ($chatExitCode -ne 0) {
            exit $chatExitCode
        }
        break
    }
    default {
        [Console]::Error.WriteLine("Unknown Arani command: $Command")
        Show-AraniUsage
        exit 2
    }
}
