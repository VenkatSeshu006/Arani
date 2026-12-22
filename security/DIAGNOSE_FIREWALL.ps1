#!/usr/bin/env powershell
<#
.SYNOPSIS
Diagnose Arani egress firewall status and runtime connectivity.

.DESCRIPTION
Inspects legacy rules and loopback connectivity. Its external connectivity
probe has no baseline comparison and cannot establish that the firewall blocks
the target.
#>

param(
    [switch]$FixRules
)

$ErrorActionPreference = "Stop"

function Test-Administrator {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    return $admin
}

Write-Host "=== ARANI EGRESS FIREWALL DIAGNOSTIC ===" -ForegroundColor Cyan

# Check admin
if (-not (Test-Administrator)) {
    Write-Host "ERROR: Must run as Administrator" -ForegroundColor Red
    exit 1
}

# Get Python info
$pythonPath = (Get-Command python.exe | Select-Object -ExpandProperty Source)
Write-Host "Python: $pythonPath" -ForegroundColor Green

# Check existing rules
Write-Host "`n=== Existing Arani Firewall Rules ===" -ForegroundColor Cyan
$rules = Get-NetFirewallRule -DisplayName "Arani Web Egress Block*" -PolicyStore ActiveStore -ErrorAction SilentlyContinue
Write-Host "Found: $($rules.Count) rules"

if ($rules.Count -gt 0) {
    foreach ($rule in $rules) {
        Write-Host "`nRule: $($rule.DisplayName)"
        Write-Host "  Enabled: $($rule.Enabled)"
        Write-Host "  Action: $($rule.Action)"
        Write-Host "  Direction: $($rule.Direction)"
        
        $appFilter = Get-NetFirewallApplicationFilter -AssociatedNetFirewallRule $rule
        Write-Host "  Program: $($appFilter.Program)"
        
        $addressFilter = Get-NetFirewallAddressFilter -AssociatedNetFirewallRule $rule
        Write-Host "  Remote Address: $($addressFilter.RemoteAddress)"
    }
}

# Check for conflicting or allow rules
Write-Host "`n=== Checking for Conflicting Rules ===" -ForegroundColor Cyan
$conflictRules = Get-NetFirewallRule -PolicyStore ActiveStore -ErrorAction SilentlyContinue | 
    Where-Object { $_.Direction -eq "Outbound" -and $_.Action -eq "Allow" }

$pythonAllowRules = $conflictRules | 
    ForEach-Object {
        $appFilter = Get-NetFirewallApplicationFilter -AssociatedNetFirewallRule $_ -ErrorAction SilentlyContinue
        if ($appFilter -and $appFilter.Program -like "*python*") {
            $_
        }
    }

if ($pythonAllowRules.Count -gt 0) {
    Write-Host "WARNING: Found $($pythonAllowRules.Count) allow rules for Python" -ForegroundColor Yellow
    $pythonAllowRules | Select-Object DisplayName, Action, Enabled | Format-Table
}

# Loopback test
Write-Host "`n=== Loopback Connectivity Test ===" -ForegroundColor Cyan
try {
    $result = Invoke-WebRequest http://127.0.0.1:8765/api/v1/health -TimeoutSec 2 -ErrorAction Stop
    Write-Host "Loopback (127.0.0.1): REACHABLE" -ForegroundColor Green
} catch {
    Write-Host "Loopback (127.0.0.1): UNREACHABLE" -ForegroundColor Red
    Write-Host "  Reason: $($_.Exception.Message.Split("`n")[0])" -ForegroundColor Gray
}

# IPv6 loopback test
Write-Host "`nIPv6 Loopback (::1): Testing..." -ForegroundColor Cyan
try {
    $result = Invoke-WebRequest http://[::1]:8765/api/v1/health -TimeoutSec 2 -ErrorAction Stop
    Write-Host "IPv6 Loopback (::1): REACHABLE" -ForegroundColor Green
} catch {
    Write-Host "IPv6 Loopback (::1): UNREACHABLE (expected if IPv6 not configured)" -ForegroundColor Gray
}

# Inconclusive private network probe
Write-Host "`n=== Inconclusive Network Connectivity Probe ===" -ForegroundColor Cyan
Write-Host "Testing connection to private network (192.168.29.1:80)..." -ForegroundColor Gray
Write-Warning "This diagnostic has no baseline reachability check; a timeout or refusal is inconclusive and cannot be reported as a firewall pass."

try {
    $socket = New-Object System.Net.Sockets.TcpClient
    $socket.ReceiveTimeout = 1500
    $socket.SendTimeout = 1500
    
    $connectResult = $socket.BeginConnect("192.168.29.1", 80, $null, $null)
    $connected = $connectResult.AsyncWaitHandle.WaitOne(1500)
    
    if ($connected -and $socket.Connected) {
        Write-Host "Private network 192.168.29.1:80: CONNECTED" -ForegroundColor Red
        Write-Host "  STATUS: FIREWALL RULE NOT WORKING - Connection should be BLOCKED" -ForegroundColor Red
        $socket.Close()
    } else {
        Write-Host "Private network 192.168.29.1:80: No connection established" -ForegroundColor Yellow
        Write-Host "  STATUS: INCONCLUSIVE - target may be unavailable or the connection may be blocked" -ForegroundColor Yellow
    }
} catch [System.Net.Sockets.SocketException] {
    $ex = $_.Exception
    if ($ex.SocketErrorCode -eq "ConnectionRefused" -or $ex.SocketErrorCode -eq "NetworkUnreachable" -or $ex.SocketErrorCode -eq "TimedOut") {
        Write-Host "Private network 192.168.29.1:80: No connection established ($($ex.SocketErrorCode))" -ForegroundColor Yellow
        Write-Host "  STATUS: INCONCLUSIVE - target may be unavailable or the connection may be blocked" -ForegroundColor Yellow
    } else {
        Write-Host "Private network 192.168.29.1:80: Error - $($ex.SocketErrorCode)" -ForegroundColor Yellow
    }
} catch {
    Write-Host "Private network 192.168.29.1:80: Error - $($_.Exception.Message.Split("`n")[0])" -ForegroundColor Yellow
}

# Summary
Write-Host "`n=== SUMMARY ===" -ForegroundColor Cyan
if ($rules.Count -eq 0) {
    Write-Host "NO FIREWALL RULES FOUND - Rules need to be created" -ForegroundColor Red
} else {
    Write-Host "Firewall rules installed: $($rules.Count)" -ForegroundColor Green
}

Write-Host "`nTo create firewall rules, use:" -ForegroundColor Gray
Write-Host "  security\CREATE_ARANI_EGRESS_FIREWALL.ps1" -ForegroundColor Gray
