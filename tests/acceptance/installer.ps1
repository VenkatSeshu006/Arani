#requires -Version 7.2
param([Parameter(Mandatory)][string]$Directory,
      [string]$Root = (Join-Path $env:TEMP ("Arani QA " + [guid]::NewGuid())),
      [switch]$ResumeFirstInstall)
$ErrorActionPreference = 'Stop'
$builder = Join-Path $PSScriptRoot '../../tools/New-AraniInstaller.ps1'
$first = Join-Path $Directory 'Install-Arani-Dev.ps1'
if (!$ResumeFirstInstall) {
    if (Test-Path -LiteralPath $Root) { throw 'Test root must be new' }
    & $builder -Directory $Directory -Unsigned
    & $first -Root $Root
}
$a = (& $first -Action Status -Root $Root).current
if (!$a) { throw 'Initial install failed' }
$marker = [guid]::NewGuid().ToString('N')
$fixture = Join-Path $Root $marker
New-Item -ItemType Directory -Path $fixture | Out-Null
$archive = Join-Path $fixture 'arani.zip'
Copy-Item -LiteralPath (Join-Path $Directory 'arani.zip') -Destination $archive
$zip = [IO.Compression.ZipFile]::Open($archive, 'Update')
try { $zip.CreateEntry("build-$marker.txt") | Out-Null } finally { $zip.Dispose() }
& $builder -Directory $fixture -Unsigned
$second = Join-Path $fixture 'Install-Arani-Dev.ps1'
$workspace = "workspace/$marker.txt"
$memory = "memory/$marker.md"
Set-Content -LiteralPath (Join-Path $Root "$a/$workspace") -Value 'before'
Set-Content -LiteralPath (Join-Path $Root "$a/$memory") -Value 'remember'
& $second -Root $Root
$b = (& $second -Action Status -Root $Root).current
if (!$b -or $a -eq $b -or !(Test-Path -LiteralPath (Join-Path $Root "$b/build-$marker.txt"))) { throw 'Wrong upgrade' }
foreach ($file in @($workspace,$memory)) {
    if (!(Test-Path -LiteralPath (Join-Path $Root "$b/$file"))) { throw "Lost $file" }
}
Set-Content -LiteralPath (Join-Path $Root "$b/$workspace") -Value 'after'
[IO.File]::AppendAllText($archive,'tamper')
try { & $second -Root $Root; throw 'Accepted tampered archive' }
catch { if ($_.Exception.Message -notmatch 'digest mismatch') { throw } }
if ((& $second -Action Status -Root $Root).current -ne $b) { throw 'Failed upgrade changed active build' }
& $second -Action Rollback -Root $Root
if ((& $second -Action Status -Root $Root).current -ne $a) { throw 'Wrong rollback' }
if ((Get-Content -LiteralPath (Join-Path $Root "$a/$workspace")) -ne 'after') { throw 'Rollback lost work' }
& $first -Root $Root -Action Run -CliArgs @('--help') | Out-Null
Write-Output "Install, upgrade, archive rejection and rollback passed in $Root"
