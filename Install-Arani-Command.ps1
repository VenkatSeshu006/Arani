param(
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

if (-not $env:LOCALAPPDATA) {
    throw 'LOCALAPPDATA is not set; cannot determine the per-user command directory.'
}

$installDirectory = Join-Path $env:LOCALAPPDATA 'Arani\bin'
$commandPath = Join-Path $installDirectory 'arani.cmd'
$installedScript = Join-Path $installDirectory 'arani.ps1'
$rootFile = Join-Path $installDirectory 'arani-root.txt'
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
$pathEntries = @($userPath -split ';' | Where-Object { $_ })

if ($Uninstall) {
    foreach ($file in @($commandPath, $installedScript, $rootFile)) {
        if (Test-Path -LiteralPath $file) {
            Remove-Item -LiteralPath $file -Force
        }
    }

    $updatedPath = @($pathEntries | Where-Object { $_.TrimEnd('\') -ine $installDirectory.TrimEnd('\') }) -join ';'
    [Environment]::SetEnvironmentVariable('Path', $updatedPath, 'User')
    $remainingPath = @($env:Path -split ';' | Where-Object { $_ -and $_.TrimEnd('\') -ine $installDirectory.TrimEnd('\') })
    $env:Path = $remainingPath -join ';'
    Write-Host 'Removed the Arani command from this Windows user.'
    Write-Host 'Open a new terminal to refresh its environment.'
    return
}

$sourceScript = Join-Path $PSScriptRoot 'Arani.ps1'
if (-not (Test-Path -LiteralPath $sourceScript)) {
    throw "Arani command script was not found at '$sourceScript'."
}

New-Item -ItemType Directory -Path $installDirectory -Force | Out-Null
Copy-Item -LiteralPath $sourceScript -Destination $installedScript -Force
Set-Content -LiteralPath $rootFile -Value $PSScriptRoot -Encoding ascii
Set-Content -LiteralPath $commandPath -Value @'
@echo off
powershell.exe -NoProfile -File "%LOCALAPPDATA%\Arani\bin\arani.ps1" %*
exit /b %ERRORLEVEL%
'@ -Encoding ascii

$updatedEntries = @($installDirectory) + @(
    $pathEntries | Where-Object { $_.TrimEnd('\') -ine $installDirectory.TrimEnd('\') }
)
[Environment]::SetEnvironmentVariable('Path', ($updatedEntries -join ';'), 'User')
$currentEntries = @($env:Path -split ';' | Where-Object { $_ -and $_.TrimEnd('\') -ine $installDirectory.TrimEnd('\') })
$env:Path = (@($installDirectory) + $currentEntries) -join ';'

Write-Host "Installed 'arani' for this Windows user."
Write-Host "Run 'arani ui' to open the UI, 'arani stop' to stop it, or 'arani chat' for terminal chat."
Write-Host 'The command is available in this terminal and new terminals. Rerun this installer if you move the Arani checkout.'
