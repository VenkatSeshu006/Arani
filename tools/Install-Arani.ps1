#requires -Version 7.2
[CmdletBinding()]
param(
    [ValidateSet('Install','Rollback','Run','Status')]
    [string]$Action = 'Install',
    [string]$Root = (Join-Path $env:LOCALAPPDATA 'Arani\managed'),
    [string[]]$CliArgs = @()
)
$ErrorActionPreference = 'Stop'
$expected = '@ARCHIVE_SHA256@'
if ($expected -notmatch '^[A-F0-9]{64}$') { throw 'Use the generated release installer.' }
$Root = [IO.Path]::GetFullPath($Root)
[IO.Directory]::CreateDirectory($Root) | Out-Null
$lock = [IO.File]::Open((Join-Path $Root 'session.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
$state = Join-Path $Root 'active.json'
$oldEnv = $env:UV_PROJECT_ENVIRONMENT
try {
    $current = $previous = $null
    if (Test-Path -LiteralPath $state) {
        $record = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
        $current = $record.current
        $previous = $record.previous
        foreach ($id in @($current,$previous)) {
            if ($null -ne $id -and $id -notmatch '^[a-f0-9]{32}$') { throw 'Invalid release ID' }
        }
    }
    if ($Action -eq 'Status') { return [pscustomobject]@{current=$current; previous=$previous} }
    if ($Action -eq 'Install') {
        $next = [guid]::NewGuid().ToString('N')
        $dir = Join-Path $Root $next
        $zip = [IO.File]::OpenRead((Join-Path $PSScriptRoot 'arani.zip'))
        try {
            if ((Get-FileHash -InputStream $zip -Algorithm SHA256).Hash -ne $expected) {
                throw 'Release archive digest mismatch'
            }
            $zip.Position = 0
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, $dir)
        } finally { $zip.Dispose() }
        if ($current) {
            $source = Join-Path $Root $current
            foreach ($item in @('config.yaml','.env')) {
                $file = Join-Path $source $item
                if (Test-Path -LiteralPath $file) { Copy-Item -LiteralPath $file -Destination $dir }
            }
            Get-ChildItem -LiteralPath (Join-Path $source 'memory') -File -Force |
                Where-Object Extension -In '.md','.db','.sqlite','.sqlite3','.json' |
                Copy-Item -Destination (Join-Path $dir 'memory')
        }
        foreach ($item in @('workspace','data')) {
            $shared = Join-Path $Root $item
            [IO.Directory]::CreateDirectory($shared) | Out-Null
            New-Item -ItemType Junction -Path (Join-Path $dir $item) -Target $shared | Out-Null
        }
    } else {
        $next = if ($Action -eq 'Rollback') { $previous } else { $current }
        if (!$next) { throw 'No release available for this action' }
        $dir = Join-Path $Root $next
    }
    Push-Location -LiteralPath $dir
    try {
        $env:UV_PROJECT_ENVIRONMENT = Join-Path $dir '.venv'
        $python = Join-Path $dir '.venv\Scripts\python.exe'
        if ($Action -eq 'Run') {
            & $python arani.py @CliArgs
            if ($LASTEXITCODE) { throw "Arani exited with $LASTEXITCODE" }
            return
        }
        if ($Action -eq 'Install') {
            & uv sync --locked --no-install-project --python 3.13 --quiet
            if ($LASTEXITCODE) { throw 'Dependency installation failed' }
        }
        & uv pip check --python $python
        if ($LASTEXITCODE) { throw 'Dependency check failed' }
        if (!(Test-Path -LiteralPath 'desktop/dist/index.html' -PathType Leaf)) { throw 'Missing UI' }
        & $python arani.py --help | Out-Null
        if ($LASTEXITCODE) { throw 'CLI startup failed' }
    } finally { Pop-Location }
    $pending = Join-Path $Root ([guid]::NewGuid().ToString('N') + '.tmp')
    @{current=$next; previous=$current} | ConvertTo-Json | Set-Content -LiteralPath $pending -Encoding utf8
    [IO.File]::Move($pending, $state, $true)
    Write-Output "Active release $next"
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $oldEnv
    $lock.Dispose()
}
