<#
.SYNOPSIS
    Register, inspect, or remove the Arani API Windows Scheduled Task.
    Adapted from OpenJarvis deploy/windows/jarvis-service.ps1 (Apache-2.0).

.USAGE
    powershell -ExecutionPolicy Bypass -File tools\Arani-Service.ps1 install
    powershell -ExecutionPolicy Bypass -File tools\Arani-Service.ps1 status
    powershell -ExecutionPolicy Bypass -File tools\Arani-Service.ps1 uninstall
#>

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('install', 'uninstall', 'status')]
    [string] $Command = 'status',

    [string] $ListenHost = '127.0.0.1',
    [int]    $ListenPort = 8765
)

$ErrorActionPreference = 'Stop'
$TaskName = 'AraniAPI'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

if ($Command -eq 'status') {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        Write-Host "[info] Task '$TaskName' is not installed." -ForegroundColor Yellow
        exit 0
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "[ok] $TaskName state=$($task.State) last_run=$($info.LastRunTime) last_result=$($info.LastTaskResult)" -ForegroundColor Green
    exit 0
}

if ($Command -eq 'uninstall') {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "[ok] Removed scheduled task '$TaskName'." -ForegroundColor Green
    exit 0
}

$isLoopback = ($ListenHost -eq '127.0.0.1' -or $ListenHost -eq 'localhost')
if (-not $isLoopback -and -not $env:ARANI_API_KEY) {
    Write-Error "Refusing non-loopback bind ($ListenHost) without ARANI_API_KEY set."
    exit 1
}

$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvCmd) {
    Write-Error "uv executable not found on PATH."
    exit 1
}

$action = New-ScheduledTaskAction `
    -Execute $uvCmd.Source `
    -Argument "run python run_api.py --host $ListenHost --port $ListenPort" `
    -WorkingDirectory $RepoRoot

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Force | Out-Null

Write-Host "[ok] Registered scheduled task '$TaskName' on ${ListenHost}:${ListenPort} ($RepoRoot)." -ForegroundColor Green
