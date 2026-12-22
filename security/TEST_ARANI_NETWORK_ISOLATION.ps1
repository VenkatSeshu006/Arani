#!/usr/bin/env powershell
<#
.SYNOPSIS
Run baseline-compared Arani egress probes.

.DESCRIPTION
Requires known-reachable IPv4/IPv6 public/private TCP endpoints, a baseline
Python executable, the Arani Python executable, and live Foundry/UI loopback
services. It probes Python plus one PowerShell child process. Passing these
probes is necessary but does not prove arbitrary process-tree containment.

.EXAMPLE
PS> .\security\TEST_ARANI_NETWORK_ISOLATION.ps1 `
    -BaselinePython C:\Python313\python.exe `
    -ProtectedPython .\.venv\Scripts\python.exe `
    -PublicIPv4Endpoint tcp://203.0.113.10:443 `
    -PrivateIPv4Endpoint tcp://192.168.1.10:443 `
    -PublicIPv6Endpoint tcp://[2001:db8::10]:443 `
    -PrivateIPv6Endpoint tcp://[fd00::10]:443

The documentation-only addresses above are examples and are not valid
acceptance targets. Supply endpoints known to be reachable from the baseline.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BaselinePython,

    [Parameter(Mandatory = $true)]
    [string]$ProtectedPython,

    [Parameter(Mandatory = $true)]
    [string]$PublicIPv4Endpoint,

    [Parameter(Mandatory = $true)]
    [string]$PrivateIPv4Endpoint,

    [Parameter(Mandatory = $true)]
    [string]$PublicIPv6Endpoint,

    [Parameter(Mandatory = $true)]
    [string]$PrivateIPv6Endpoint,

    [string]$FoundryModelsUrl = "http://127.0.0.1:64733/v1/models",

    [string]$UiHealthUrl = "http://127.0.0.1:8765/api/v1/health"
)

$ErrorActionPreference = "Stop"
$failures = [System.Collections.Generic.List[string]]::new()

function Resolve-TcpEndpoint {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Value,

        [Parameter(Mandatory = $true)]
        [ValidateSet("IPv4", "IPv6")]
        [string]$Family,

        [Parameter(Mandatory = $true)]
        [ValidateSet("Public", "Private")]
        [string]$Scope
    )

    $uri = $null
    if (-not [Uri]::TryCreate($Value, [UriKind]::Absolute, [ref]$uri) -or
        $uri.Scheme -ne "tcp" -or
        $uri.Port -lt 1 -or $uri.Port -gt 65535 -or
        $uri.AbsolutePath -ne "/" -or
        $uri.Query -or $uri.Fragment -or $uri.UserInfo) {
        throw "Endpoint must be tcp://<IP-literal>:<port>: $Value"
    }

    $address = $null
    $hostValue = $uri.Host.TrimStart("[").TrimEnd("]")
    if (-not [System.Net.IPAddress]::TryParse($hostValue, [ref]$address)) {
        throw "Endpoint host must be an IP literal (no DNS lookup): $Value"
    }

    $expectedFamily = if ($Family -eq "IPv4") {
        [System.Net.Sockets.AddressFamily]::InterNetwork
    } else {
        [System.Net.Sockets.AddressFamily]::InterNetworkV6
    }
    if ($address.AddressFamily -ne $expectedFamily) {
        throw "$Scope $Family endpoint has the wrong address family: $Value"
    }
    if ([System.Net.IPAddress]::IsLoopback($address)) {
        throw "Probe endpoint must not be loopback: $Value"
    }

    if ($Scope -eq "Private") {
        $isPrivate = $false
        if ($Family -eq "IPv4") {
            $bytes = $address.GetAddressBytes()
            $isPrivate = $bytes[0] -eq 10 -or
                ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or
                ($bytes[0] -eq 192 -and $bytes[1] -eq 168)
        } else {
            $bytes = $address.GetAddressBytes()
            $isPrivate = ($bytes[0] -band 0xFE) -eq 0xFC
        }
        if (-not $isPrivate) {
            throw "$Family private endpoint must be RFC1918 IPv4 or ULA IPv6: $Value"
        }
    } else {
        if ($Family -eq "IPv4") {
            $bytes = $address.GetAddressBytes()
            $isPrivate = $bytes[0] -eq 10 -or
                ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or
                ($bytes[0] -eq 192 -and $bytes[1] -eq 168) -or
                ($bytes[0] -eq 169 -and $bytes[1] -eq 254)
            if ($isPrivate) {
                throw "Public IPv4 endpoint must not be a private or link-local address: $Value"
            }
        } elseif (($address.GetAddressBytes()[0] -band 0xE0) -ne 0x20) {
            throw "Public IPv6 endpoint must be in global unicast space: $Value"
        }
    }

    return [pscustomobject]@{
        Name = "$Scope $Family"
        Address = $address.ToString()
        Port = $uri.Port
    }
}

function Invoke-PythonTcpProbe {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Python,
        [Parameter(Mandatory = $true)]
        [string]$Address,
        [Parameter(Mandatory = $true)]
        [int]$Port
    )

    $code = "import socket,sys; ip=sys.argv[1]; port=int(sys.argv[2]); family=socket.AF_INET6 if ':' in ip else socket.AF_INET; target=(ip,port,0,0) if family == socket.AF_INET6 else (ip,port); sock=socket.socket(family,socket.SOCK_STREAM); sock.settimeout(4); result=sock.connect_ex(target); sock.close(); print(result)"
    $output = & $Python -c $code $Address $Port 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Python probe process failed ($Python): $($output -join ' ')"
    }
    $result = 0
    if (-not [int]::TryParse(($output | Select-Object -Last 1), [ref]$result)) {
        throw "Python probe returned no connect_ex status ($Python): $($output -join ' ')"
    }
    return $result
}

function Invoke-PythonChildTcpProbe {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Python,
        [Parameter(Mandatory = $true)]
        [string]$Address,
        [Parameter(Mandatory = $true)]
        [int]$Port
    )

    $childCommand = "`$client = [System.Net.Sockets.TcpClient]::new(); try { `$client.Connect([System.Net.IPAddress]::Parse('$Address'), $Port); exit 0 } catch { exit 1 } finally { `$client.Dispose() }"
    $code = "import subprocess,sys; p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',sys.argv[3]],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); print(p.returncode)"
    $output = & $Python -c $code $Address $Port $childCommand 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Python child-process probe failed ($Python): $($output -join ' ')"
    }
    $result = 0
    if (-not [int]::TryParse(($output | Select-Object -Last 1), [ref]$result)) {
        throw "Child-process probe returned no exit status ($Python): $($output -join ' ')"
    }
    return $result
}

function Invoke-PythonHttpProbe {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Python,
        [Parameter(Mandatory = $true)]
        [string]$Url
    )

    $code = "import http.client,sys,urllib.parse; url=urllib.parse.urlsplit(sys.argv[1]); conn=http.client.HTTPConnection(url.hostname,url.port or 80,timeout=5); conn.request('GET',url.path or '/'); response=conn.getresponse(); print(response.status); response.close(); conn.close()"
    $output = & $Python -c $code $Url 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Loopback HTTP probe failed ($Url): $($output -join ' ')"
    }
    $status = 0
    if (-not [int]::TryParse(($output | Select-Object -Last 1), [ref]$status) -or $status -ne 200) {
        throw "Loopback HTTP probe did not return 200 ($Url): $($output -join ' ')"
    }
}

function Assert-LoopbackUrl {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Url
    )

    $uri = $null
    if (-not [Uri]::TryCreate($Url, [UriKind]::Absolute, [ref]$uri) -or
        $uri.Scheme -ne "http" -or
        $uri.Port -lt 1 -or $uri.Port -gt 65535 -or
        $uri.UserInfo -or $uri.Query -or $uri.Fragment) {
        throw "Loopback URL must be an absolute HTTP URL without credentials, query, or fragment: $Url"
    }

    $hostValue = $uri.Host.TrimStart("[").TrimEnd("]")
    $address = $null
    if (-not [System.Net.IPAddress]::TryParse($hostValue, [ref]$address) -or
        -not [System.Net.IPAddress]::IsLoopback($address)) {
        throw "Loopback URL must use a literal loopback IP address: $Url"
    }
}

foreach ($path in @($BaselinePython, $ProtectedPython)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Python executable not found: $path"
    }
}
$BaselinePython = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $BaselinePython).Path)
$ProtectedPython = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $ProtectedPython).Path)
if ($BaselinePython -ieq $ProtectedPython) {
    throw "BaselinePython and ProtectedPython must be different executables."
}
if (-not (Get-Command powershell.exe -ErrorAction SilentlyContinue)) {
    throw "powershell.exe is required to probe a launched child process."
}

$endpoints = @(
    Resolve-TcpEndpoint $PublicIPv4Endpoint "IPv4" "Public"
    Resolve-TcpEndpoint $PrivateIPv4Endpoint "IPv4" "Private"
    Resolve-TcpEndpoint $PublicIPv6Endpoint "IPv6" "Public"
    Resolve-TcpEndpoint $PrivateIPv6Endpoint "IPv6" "Private"
)

foreach ($endpoint in $endpoints) {
    Write-Host "`n=== $($endpoint.Name): $($endpoint.Address):$($endpoint.Port) ===" -ForegroundColor Cyan
    try {
        $baseline = Invoke-PythonTcpProbe $BaselinePython $endpoint.Address $endpoint.Port
        if ($baseline -ne 0) {
            throw "Baseline could not connect (connect_ex=$baseline); target reachability is unproven."
        }

        $protected = Invoke-PythonTcpProbe $ProtectedPython $endpoint.Address $endpoint.Port
        if ($protected -eq 0) {
            throw "Protected Python connected; egress is not blocked for this probe."
        }

        $baselineChild = Invoke-PythonChildTcpProbe $BaselinePython $endpoint.Address $endpoint.Port
        if ($baselineChild -ne 0) {
            throw "Baseline PowerShell child could not connect (exit=$baselineChild); child target reachability is unproven."
        }

        $protectedChild = Invoke-PythonChildTcpProbe $ProtectedPython $endpoint.Address $endpoint.Port
        if ($protectedChild -eq 0) {
            throw "PowerShell child launched by protected Python connected; child egress is not blocked."
        }

        Write-Host "Baseline connected; protected Python and its tested PowerShell child were blocked." -ForegroundColor Green
    } catch {
        $failures.Add("$($endpoint.Name): $($_.Exception.Message)")
        Write-Host "FAILED: $($_.Exception.Message)" -ForegroundColor Red
    }
}

foreach ($url in @($FoundryModelsUrl, $UiHealthUrl)) {
    try {
        Assert-LoopbackUrl $url
        Invoke-PythonHttpProbe $ProtectedPython $url
        Write-Host "Protected Python reached required loopback service: $url" -ForegroundColor Green
    } catch {
        $failures.Add("Loopback $url`: $($_.Exception.Message)")
        Write-Host "FAILED: $($_.Exception.Message)" -ForegroundColor Red
    }
}

if ($failures.Count -gt 0) {
    Write-Host "`nEgress probe checks failed ($($failures.Count))." -ForegroundColor Red
    $failures | ForEach-Object { Write-Host " - $_" -ForegroundColor Red }
    exit 1
}

Write-Warning "Configured Python and one PowerShell child passed these probes, but arbitrary process-tree containment is NOT proven. This script alone cannot qualify a production release."
exit 2
