#requires -Version 7.2
[CmdletBinding(DefaultParameterSetName='Signed')]
param(
    [Parameter(Mandatory)][string]$Directory,
    [Parameter(Mandatory,ParameterSetName='Signed')][string]$Thumbprint,
    [Parameter(Mandatory,ParameterSetName='Signed')][uri]$TimestampServer,
    [Parameter(Mandatory,ParameterSetName='Dev')][switch]$Unsigned
)
$ErrorActionPreference = 'Stop'
$hash = (Get-FileHash -LiteralPath (Join-Path $Directory 'arani.zip') -Algorithm SHA256).Hash
$template = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'Install-Arani.ps1') -Raw
$name = if ($Unsigned) { 'Install-Arani-Dev.ps1' } else { 'Install-Arani.ps1' }
$output = Join-Path $Directory $name
if (Test-Path -LiteralPath $output) { throw 'Installer already exists' }
$temp = Join-Path $Directory ("build-" + [guid]::NewGuid() + ".ps1")
$template.Replace('@ARCHIVE_SHA256@',$hash) | Set-Content -LiteralPath $temp -Encoding utf8BOM
if (!$Unsigned) {
    $cert = Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert |
        Where-Object { $_.Thumbprint -eq $Thumbprint -and $_.HasPrivateKey } | Select-Object -First 1
    if (!$cert) { throw 'No matching Windows code signing certificate with a private key' }
    $sig = Set-AuthenticodeSignature -LiteralPath $temp -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampServer.AbsoluteUri
    $check = Get-AuthenticodeSignature -LiteralPath $temp
    if ($sig.Status -ne 'Valid' -or $check.Status -ne 'Valid' -or !$check.TimeStamperCertificate -or
        $check.SignerCertificate.Thumbprint -ne $Thumbprint) { throw 'Signature or timestamp verification failed' }
}
Move-Item -LiteralPath $temp -Destination $output
