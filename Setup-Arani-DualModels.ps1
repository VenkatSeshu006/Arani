#!/usr/bin/env pwsh
<#
.SYNOPSIS
    Setup Arani with dual models for local development
.DESCRIPTION
    Loads the chat model and task model into Foundry Local for Arani
#>

$ErrorActionPreference = "Stop"

Write-Host "╔══════════════════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "║  Arani Dual Model Setup                                  ║" -ForegroundColor Cyan
Write-Host "╚══════════════════════════════════════════════════════════╝" -ForegroundColor Cyan

Write-Host ""
Write-Host "Checking for Foundry Local..." -ForegroundColor Yellow

try {
    $status = foundry server status --output json | ConvertFrom-Json
    $baseUrl = ($status.webUrls | Select-Object -First 1)
    if (-not $baseUrl) { $baseUrl = "http://127.0.0.1:64733" }
    $response = Invoke-WebRequest -Uri "$baseUrl/v1/models" -ErrorAction Stop
    Write-Host "Foundry Local is running at $baseUrl" -ForegroundColor Green
} catch {
    Write-Host "Foundry Local is NOT running" -ForegroundColor Red
    Write-Host ""
    Write-Host "Start Foundry in another terminal:" -ForegroundColor Yellow
    Write-Host "  foundry server start --idle-timeout 30" -ForegroundColor Cyan
    Write-Host ""
    exit 1
}

Write-Host ""
Write-Host "Loading chat model..." -ForegroundColor Yellow
Write-Host "  Model: qwen2.5-0.5b" -ForegroundColor DarkGray

$startTime = Get-Date
try {
    $proc = Start-Process -FilePath "foundry" -ArgumentList "model", "load", "qwen2.5-0.5b" `
        -NoNewWindow -PassThru -Wait
    if ($proc.ExitCode -eq 0) {
        $elapsed = (Get-Date) - $startTime
        Write-Host "Chat model loaded in $($elapsed.TotalSeconds.ToString('0.0'))s" -ForegroundColor Green
    } else {
        Write-Host "Failed to load chat model (exit code: $($proc.ExitCode))" -ForegroundColor Red
        exit 1
    }
} catch {
    Write-Host "Error loading chat model: $_" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Loading task model..." -ForegroundColor Yellow
Write-Host "  Model: qwen2.5-coder-3b-instruct-generic-gpu:2" -ForegroundColor DarkGray

$startTime = Get-Date
try {
    $proc = Start-Process -FilePath "foundry" -ArgumentList "model", "load", "qwen2.5-coder-3b-instruct-generic-gpu:2" `
        -NoNewWindow -PassThru -Wait
    if ($proc.ExitCode -eq 0) {
        $elapsed = (Get-Date) - $startTime
        Write-Host "Task model loaded in $($elapsed.TotalSeconds.ToString('0.0'))s" -ForegroundColor Green
    } else {
        Write-Host "Failed to load task model (exit code: $($proc.ExitCode))" -ForegroundColor Red
        Write-Host "  This is optional - Arani will load it on-demand" -ForegroundColor Yellow
    }
} catch {
    Write-Host "Warning: Could not load task model: $_" -ForegroundColor Yellow
    Write-Host "  Arani will load it on-demand when needed" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Verifying models in Foundry..." -ForegroundColor Yellow

try {
    $response = Invoke-WebRequest -Uri "$baseUrl/v1/models" -ErrorAction Stop
    $models = ($response.Content | ConvertFrom-Json).data
    $modelNames = $models.id -join "`n  "
    Write-Host "Available models:" -ForegroundColor Green
    Write-Host "  $modelNames" -ForegroundColor DarkGray
} catch {
    Write-Host "Could not verify models: $_" -ForegroundColor Red
}

Write-Host ""
Write-Host "Setup Complete! Arani is ready to run." -ForegroundColor Green
Write-Host ""
Write-Host "Next step: Start Arani in another terminal" -ForegroundColor Yellow
Write-Host "  uv run arani.py" -ForegroundColor Cyan
Write-Host ""
Write-Host "Configuration:" -ForegroundColor Yellow
Write-Host "  Chat model:  qwen2.5-0.5b (fast, always ready)" -ForegroundColor DarkGray
Write-Host "  Task model:  qwen2.5-coder-3b-instruct-generic-gpu:2 (loaded on-demand)" -ForegroundColor DarkGray
Write-Host "  Edit config.yaml to customize models" -ForegroundColor DarkGray

Write-Host ""
Write-Host "Tips:" -ForegroundColor Yellow
Write-Host "  • Type 'exit' to quit Arani" -ForegroundColor Dim
Write-Host "  • Chat and questions use the fast model" -ForegroundColor Dim
Write-Host "  • Tasks automatically load the powerful model" -ForegroundColor Dim
Write-Host "  • No session disruption - everything stays in terminal" -ForegroundColor Dim
