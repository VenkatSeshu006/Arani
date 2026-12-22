param(
    [Parameter(Mandatory = $true)]
    [string[]]$ExecutablePaths
)

$ErrorActionPreference = "Stop"

$BlockedRemoteRanges = @(
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/4",
    "240.0.0.0/4",
    "255.255.255.255/32",
    "::/128",
    "::ffff:0:0/96",
    "100::/64",
    "2001::/23",
    "2001:db8::/32",
    "2002::/16",
    "fc00::/7",
    "fe80::/10",
    "ff00::/8"
)

if (-not ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell session (Administrator)."
}

if (-not $ExecutablePaths -or $ExecutablePaths.Count -eq 0) {
    throw "Provide at least one executable path."
}

$normalizedPaths = @()
foreach ($path in $ExecutablePaths) {
    $resolved = (Resolve-Path -LiteralPath $path -ErrorAction Stop).Path
    if (-not (Test-Path -LiteralPath $resolved -PathType Leaf)) {
        throw "Executable not found: $resolved"
    }
    if ([IO.Path]::GetExtension($resolved) -ne ".exe") {
        throw "Only .exe targets are accepted: $resolved"
    }
    $normalizedPaths += [IO.Path]::GetFullPath($resolved)
}

$normalizedPaths = $normalizedPaths | Select-Object -Unique

foreach ($exePath in $normalizedPaths) {
    $pathHash = ([System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($exePath.ToLowerInvariant())) | ForEach-Object { $_.ToString("x2") }) -join ""
    $rulePrefix = "Arani Web Egress Block - $([IO.Path]::GetFileName($exePath)) - $($pathHash.Substring(0,12))"

    # WFP treats filter conditions as AND. Give each destination range its own
    # rule so distinct remote-address ranges do not become impossible to match.
    $existing = Get-NetFirewallRule -DisplayName "$rulePrefix*" -ErrorAction SilentlyContinue
    if ($existing) {
        $existing | Remove-NetFirewallRule
    }

    foreach ($range in $BlockedRemoteRanges) {
        $rangeHash = ([System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($range)) | ForEach-Object { $_.ToString("x2") }) -join ""
        $ruleName = "$rulePrefix - $($rangeHash.Substring(0,8))"

        New-NetFirewallRule `
            -DisplayName $ruleName `
            -Direction Outbound `
            -Action Block `
            -Program $exePath `
            -RemoteAddress $range `
            -Profile Any `
            -Enabled True `
            -Description "Arani research egress restriction for $range. Loopback addresses 127.0.0.1 and ::1 are intentionally not listed." | Out-Null
    }

    Write-Output "Created $($BlockedRemoteRanges.Count) per-range rules for: $exePath"
    Write-Output "Target executable: $exePath"
}

Write-Output "Firewall rules applied. Run VERIFY_ARANI_EGRESS_FIREWALL.ps1 with the same executable paths."
Write-Output "These rules are a defense-in-depth control, not a complete process/network sandbox."
