#!/usr/bin/env powershell
<#
.SYNOPSIS
Create legacy per-executable Windows Firewall block rules for selected ranges.

.DESCRIPTION
Creates TCP/UDP rules for one Python executable and a selected list of
private/special-use ranges. This does not block public Internet access, cover
child processes, or enforce Arani process-tree isolation.

.EXAMPLE
PS> .\security\CREATE_ARANI_EGRESS_FIREWALL.ps1 -PythonExecutable "C:\path\to\python.exe"

.NOTES
Requires Administrator privileges. This creates per-range outbound block rules.
#>

param(
    [Parameter(Mandatory = $false)]
    [string]$PythonExecutable,
    
    [switch]$Force
)

$ErrorActionPreference = "Stop"

# List of ranges that MUST be blocked
$BlockedRanges = @(
    "0.0.0.0/8",           # This network
    "10.0.0.0/8",          # Private
    "100.64.0.0/10",       # Shared address space
    "169.254.0.0/16",      # Link-local
    "172.16.0.0/12",       # Private
    "192.0.0.0/24",        # This network / TEST-NET-1
    "192.0.2.0/24",        # TEST-NET-2
    "192.88.99.0/24",      # IPv4 mapped IPv6
    "192.168.0.0/16",      # Private (most common)
    "198.18.0.0/15",       # Network benchmark tests
    "198.51.100.0/24",     # TEST-NET-3
    "203.0.113.0/24",      # TEST-NET-4
    "224.0.0.0/4",         # Multicast
    "240.0.0.0/4",         # Reserved
    "255.255.255.255/32"   # Broadcast
)

$IPv6BlockedRanges = @(
    "::/128",              # Unspecified
    "::1/128",             # Loopback (BUT we DON'T block this)
    "::ffff:0:0/96",       # IPv4 mapped IPv6
    "100::/64",            # Discard prefix
    "2001::/23",           # IETF protocol assignments
    "2001:db8::/32",       # Documentation
    "2001:20::/28",        # ORCHID
    "2002::/16",           # 6to4
    "fc00::/7",            # ULA
    "fe80::/10",           # Link-local
    "ff00::/8"             # Multicast
)

function Test-Administrator {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    return $admin
}

function Get-ExecutableHash {
    param([string]$Path)
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Path.ToLowerInvariant())
    $hash = [System.Security.Cryptography.SHA256]::Create().ComputeHash($bytes)
    return ($hash | ForEach-Object { $_.ToString("x2") }) -join ""
}

Write-Warning "Legacy defense-in-depth only: these rules do not provide process-tree or all-egress isolation."
Write-Host "=== CREATE LEGACY PER-EXECUTABLE BLOCK RULES ===" -ForegroundColor Cyan

# Check admin
if (-not (Test-Administrator)) {
    Write-Host "ERROR: Must run as Administrator" -ForegroundColor Red
    Write-Host "  Run PowerShell as Administrator and try again." -ForegroundColor Gray
    exit 1
}

# Get Python path
if (-not $PythonExecutable) {
    try {
        $PythonExecutable = (Get-Command python.exe | Select-Object -ExpandProperty Source)
        Write-Host "Using Python: $PythonExecutable" -ForegroundColor Green
    } catch {
        Write-Host "ERROR: Could not find python.exe in PATH" -ForegroundColor Red
        Write-Host "  Provide explicit path: -PythonExecutable 'C:\path\to\python.exe'" -ForegroundColor Gray
        exit 1
    }
} else {
    if (-not (Test-Path $PythonExecutable)) {
        Write-Host "ERROR: Python executable not found: $PythonExecutable" -ForegroundColor Red
        exit 1
    }
    Write-Host "Using Python: $PythonExecutable" -ForegroundColor Green
}

$resolvedPath = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $PythonExecutable).Path)
$pathHash = Get-ExecutableHash $resolvedPath
$rulePrefix = "Arani Egress Block - python - $($pathHash.Substring(0,12))"

# Check for existing rules
$existingRules = Get-NetFirewallRule -DisplayName "$rulePrefix*" -PolicyStore ActiveStore -ErrorAction SilentlyContinue
if ($existingRules.Count -gt 0 -and -not $Force) {
    Write-Host "`nERROR: Rules already exist ($($existingRules.Count) rules)" -ForegroundColor Yellow
    Write-Host "  Use -Force to recreate them" -ForegroundColor Gray
    Write-Host "`nExisting rules:" -ForegroundColor Cyan
    $existingRules | Select-Object DisplayName | ForEach-Object { Write-Host "    $_" }
    exit 1
}

# Remove old rules if -Force
if ($existingRules.Count -gt 0 -and $Force) {
    Write-Host "`nRemoving $($existingRules.Count) existing rules..." -ForegroundColor Yellow
    $existingRules | Remove-NetFirewallRule -Confirm:$false
}

# Create rules for IPv4 ranges
Write-Host "`nCreating IPv4 egress block rules..." -ForegroundColor Cyan

$created = 0
$ruleFailures = 0
foreach ($range in $BlockedRanges) {
    $ruleName = "$rulePrefix - $range"
    
    try {
        New-NetFirewallRule `
            -DisplayName $ruleName `
            -Direction Outbound `
            -Action Block `
            -Program $resolvedPath `
            -RemoteAddress $range `
            -Protocol TCP, UDP `
            -Enabled:$true `
            -PolicyStore ActiveStore `
            -ErrorAction Stop | Out-Null
        
        Write-Host "  ✓ $range" -ForegroundColor Green
        $created++
    } catch {
        Write-Host "  ✗ $range - Error: $($_.Exception.Message)" -ForegroundColor Red
        $ruleFailures++
    }
}

# Create rules for IPv6 ranges (excluding ::1)
Write-Host "`nCreating IPv6 egress block rules..." -ForegroundColor Cyan
foreach ($range in $IPv6BlockedRanges) {
    # Skip ::1 (loopback) - we explicitly allow it
    if ($range -eq "::1/128") {
        Write-Host "  ⊘ $range (loopback - allowed)" -ForegroundColor Gray
        continue
    }
    
    $ruleName = "$rulePrefix - $range"
    
    try {
        New-NetFirewallRule `
            -DisplayName $ruleName `
            -Direction Outbound `
            -Action Block `
            -Program $resolvedPath `
            -RemoteAddress $range `
            -Protocol TCP, UDP `
            -Enabled:$true `
            -PolicyStore ActiveStore `
            -ErrorAction Stop | Out-Null
        
        Write-Host "  ✓ $range" -ForegroundColor Green
        $created++
    } catch {
        Write-Host "  ✗ $range - Error: $($_.Exception.Message)" -ForegroundColor Red
        $ruleFailures++
    }
}

# Summary
Write-Host "`n=== SUMMARY ===" -ForegroundColor Cyan
Write-Host "Created: $created rules" -ForegroundColor Green
Write-Host "Python: $resolvedPath" -ForegroundColor Green
if ($ruleFailures -gt 0) {
    throw "Failed to create $ruleFailures firewall rule(s); the partial legacy rule set is not accepted."
}
Write-Host "`nBlocked networks:" -ForegroundColor Gray
$BlockedRanges | ForEach-Object { Write-Host "  • $_" }
Write-Host "`nAllowed:" -ForegroundColor Gray
Write-Host "  • Loopback is not included in these selected block ranges; no allow rule was created."

Write-Warning "Do not treat these rules as production egress enforcement or as proof that child processes are restricted."
Write-Host "`nTo inspect these legacy rules:" -ForegroundColor Cyan
Write-Host "  powershell -ExecutionPolicy Bypass .\security\VERIFY_ARANI_EGRESS_FIREWALL.ps1" -ForegroundColor Gray

Write-Host "`nA failed connection alone is not evidence of blocking; compare against a known-reachable baseline."
