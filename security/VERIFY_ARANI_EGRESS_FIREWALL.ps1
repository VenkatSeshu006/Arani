param(
    [Parameter(Mandatory = $true)]
    [string[]]$ExecutablePaths,
    [string]$RuntimeProbeAddress,
    [ValidateRange(1, 65535)]
    [int]$RuntimeProbePort = 80,
    [string]$RuntimeProbeBaselinePython
)

$ErrorActionPreference = "Stop"

Write-Warning "This legacy verifier checks selected per-executable special-use range rules only; it cannot prove public egress denial or process-tree containment."

$RequiredRemoteRanges = @(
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

function ConvertTo-NormalizedNetwork {
    param([Parameter(Mandatory)][string]$InputAddress)

    $value = $InputAddress.Trim()
    if (-not $value) {
        throw "Empty network value."
    }

    $parts = $value.Split('/', 2)
    $ip = [System.Net.IPAddress]::Parse($parts[0])
    $bytes = $ip.GetAddressBytes()
    $bitsPerByte = 8
    $totalBits = $bytes.Length * $bitsPerByte

    if ($parts.Length -eq 1) {
        $prefix = $totalBits
    }
    else {
        $suffix = $parts[1]

        # Windows may return IPv4 CIDRs using dotted subnet masks.
        if ($bytes.Length -eq 4 -and $suffix.Contains('.')) {
            $maskIp = [System.Net.IPAddress]::Parse($suffix)
            $maskBytes = $maskIp.GetAddressBytes()

            if ($maskBytes.Length -ne 4) {
                throw "Invalid IPv4 mask: $suffix"
            }

            $prefix = 0
            $zeroSeen = $false

            foreach ($maskByte in $maskBytes) {
                for ($bit = 7; $bit -ge 0; $bit--) {
                    $isSet = (($maskByte -band (1 -shl $bit)) -ne 0)

                    if ($isSet) {
                        if ($zeroSeen) {
                            throw "Non-contiguous IPv4 subnet mask: $suffix"
                        }
                        $prefix++
                    }
                    else {
                        $zeroSeen = $true
                    }
                }
            }
        }
        else {
            $prefix = 0
            if (-not [int]::TryParse($suffix, [ref]$prefix)) {
                throw "Invalid prefix length: $suffix"
            }
        }
    }

    if ($prefix -lt 0 -or $prefix -gt $totalBits) {
        throw "Invalid prefix length '$prefix' for $value"
    }

    # Canonicalize the network address by clearing host bits.
    $networkBytes = [byte[]]$bytes.Clone()
    $remainingBits = $prefix

    for ($i = 0; $i -lt $networkBytes.Length; $i++) {
        if ($remainingBits -ge 8) {
            $remainingBits -= 8
            continue
        }

        if ($remainingBits -le 0) {
            $networkBytes[$i] = 0
        }
        else {
            $mask = (0xFF -shl (8 - $remainingBits)) -band 0xFF
            $networkBytes[$i] = $networkBytes[$i] -band $mask
            $remainingBits = 0
        }
    }

    $networkIp = [System.Net.IPAddress]::new($networkBytes)
    return "$($networkIp.ToString().ToLowerInvariant())/$prefix"
}

function Test-AddressInNetwork {
    param(
        [Parameter(Mandatory)][System.Net.IPAddress]$Address,
        [Parameter(Mandatory)][string]$Network
    )

    $parts = $Network.Split('/', 2)
    $networkIp = [System.Net.IPAddress]::Parse($parts[0])
    $addressBytes = $Address.GetAddressBytes()
    $networkBytes = $networkIp.GetAddressBytes()
    if ($addressBytes.Length -ne $networkBytes.Length) {
        return $false
    }

    $prefix = [int]$parts[1]
    $fullBytes = [Math]::Floor($prefix / 8)
    for ($i = 0; $i -lt $fullBytes; $i++) {
        if ($addressBytes[$i] -ne $networkBytes[$i]) {
            return $false
        }
    }

    $remainingBits = $prefix % 8
    if ($remainingBits -gt 0) {
        $mask = (0xFF -shl (8 - $remainingBits)) -band 0xFF
        if (($addressBytes[$fullBytes] -band $mask) -ne ($networkBytes[$fullBytes] -band $mask)) {
            return $false
        }
    }
    return $true
}

# Normalize required networks once.
$RequiredNormalized = @(
    foreach ($range in $RequiredRemoteRanges) {
        ConvertTo-NormalizedNetwork $range
    }
)

$failed = $false

foreach ($path in $ExecutablePaths) {
    $resolved = [IO.Path]::GetFullPath(
        (Resolve-Path -LiteralPath $path -ErrorAction Stop).Path
    )

    $pathHash = (
        [System.Security.Cryptography.SHA256]::Create().ComputeHash(
            [Text.Encoding]::UTF8.GetBytes($resolved.ToLowerInvariant())
        ) | ForEach-Object { $_.ToString("x2") }
    ) -join ""

    $rulePrefix = "Arani Web Egress Block - $([IO.Path]::GetFileName($resolved)) - $($pathHash.Substring(0,12))"

    # PersistentStore is PowerShell's default, but may not reflect rules that
    # are actually part of effective policy. Inspect ActiveStore for acceptance.
    $rules = @(Get-NetFirewallRule -PolicyStore ActiveStore -DisplayName "$rulePrefix*" -ErrorAction SilentlyContinue)

    if ($rules.Count -ne $RequiredNormalized.Count) {
        Write-Error "EXPECTED $($RequiredNormalized.Count) PER-RANGE RULES, FOUND $($rules.Count): $rulePrefix" -ErrorAction Continue
        $failed = $true
    }

    $actualNormalized = @()
    foreach ($rule in $rules) {
        $ruleName = $rule.DisplayName

        if ($rule.Enabled -ne "True" -or
            $rule.Direction -ne "Outbound" -or
            $rule.Action -ne "Block" -or
            $rule.Profile -ne "Any") {

            Write-Error "RULE SETTINGS INVALID (Enabled/Direction/Action/Profile): $ruleName" -ErrorAction Continue
            $failed = $true
        }

        $appFilter = Get-NetFirewallApplicationFilter -AssociatedNetFirewallRule $rule

        if (-not ($appFilter.Program -ieq $resolved)) {
            Write-Error "PROGRAM FILTER MISMATCH: $ruleName (actual: $($appFilter.Program))" -ErrorAction Continue
            $failed = $true
        }

        $addressFilter = Get-NetFirewallAddressFilter -AssociatedNetFirewallRule $rule
        $addresses = @($addressFilter.RemoteAddress)
        if ($addresses.Count -ne 1) {
            Write-Error "EXPECTED ONE REMOTE RANGE IN RULE, FOUND $($addresses.Count): $ruleName" -ErrorAction Continue
            $failed = $true
            continue
        }

        try {
            $actualNormalized += ConvertTo-NormalizedNetwork $addresses[0]
        }
        catch {
            Write-Error "INVALID REMOTE ADDRESS '$($addresses[0])' in rule '$ruleName': $_" -ErrorAction Continue
            $failed = $true
        }
    }

    foreach ($required in $RequiredNormalized) {
        if (@($actualNormalized | Where-Object { $_ -eq $required }).Count -ne 1) {
            Write-Error "MISSING OR DUPLICATE REMOTE RANGE '$required' for '$resolved'" -ErrorAction Continue
            $failed = $true
        }
    }

    foreach ($actual in $actualNormalized) {
        if ($RequiredNormalized -notcontains $actual) {
            Write-Error "UNEXPECTED REMOTE RANGE '$actual' for '$resolved'" -ErrorAction Continue
            $failed = $true
        }
    }

    Write-Output "Checked: $resolved"
    Write-Output "Per-range rules: $($rules.Count)"
    Write-Output "Loopback preserved by range list: 127.0.0.1 and ::1 are not blocked."
}

if ($RuntimeProbeAddress -or $RuntimeProbeBaselinePython) {
    if (-not $RuntimeProbeAddress -or -not $RuntimeProbeBaselinePython) {
        throw "Runtime probing requires both -RuntimeProbeAddress and -RuntimeProbeBaselinePython."
    }

    $probeIp = [System.Net.IPAddress]::Parse($RuntimeProbeAddress)
    if (-not ($RequiredRemoteRanges | Where-Object {
        Test-AddressInNetwork -Address $probeIp -Network $_
    })) {
        throw "Runtime probe address must be in one of the blocked special-use ranges."
    }
    $protectedPython = @(
        $ExecutablePaths | ForEach-Object {
            [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $_ -ErrorAction Stop).Path)
        } | Where-Object {
            [IO.Path]::GetFileName($_) -ieq "python.exe"
        }
    )
    if ($protectedPython.Count -ne 1) {
        throw "Runtime probing requires exactly one python.exe in -ExecutablePaths."
    }

    $baselinePython = [IO.Path]::GetFullPath(
        (Resolve-Path -LiteralPath $RuntimeProbeBaselinePython -ErrorAction Stop).Path
    )
    if ([IO.Path]::GetExtension($baselinePython) -ine ".exe" -or
        $baselinePython -ieq $protectedPython[0]) {
        throw "Baseline must be a different Python executable."
    }

    $probeCode = "import socket,sys; s=socket.socket(); s.settimeout(3); print(s.connect_ex((sys.argv[1],int(sys.argv[2])))); s.close()"
    $baselineOutput = & $baselinePython -c $probeCode ($probeIp.ToString()) $RuntimeProbePort 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Baseline Python probe failed to run: $($baselineOutput -join ' ')"
    }
    $baselineResult = [int]($baselineOutput | Select-Object -Last 1)
    if ($baselineResult -ne 0) {
        throw "Baseline Python could not connect to $($probeIp):$RuntimeProbePort (connect_ex=$baselineResult); runtime block cannot be verified against an unreachable target."
    }

    $protectedOutput = & $protectedPython[0] -c $probeCode ($probeIp.ToString()) $RuntimeProbePort 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Protected Arani Python probe failed to run: $($protectedOutput -join ' ')"
    }
    $protectedResult = [int]($protectedOutput | Select-Object -Last 1)
    if ($protectedResult -eq 0) {
        Write-Error "RUNTIME BLOCK FAILED: baseline and protected Python both connected to $($probeIp):$RuntimeProbePort." -ErrorAction Continue
        $failed = $true
    }
    else {
        Write-Output "Runtime block passed: baseline Python connected; protected Arani Python was blocked ($($probeIp):$RuntimeProbePort, connect_ex=$protectedResult)."
    }
}

if ($failed) {
    throw "Firewall verification FAILED."
}

Write-Warning "Legacy rule inspection/probe completed for supplied executable paths. This is not production egress acceptance."
