# Windows release lifecycle

Use PowerShell 7.2 or newer and uv on Windows with NTFS. Allow disk space for two Python environments and access to the locked dependencies. This per-user installer does not register services or change PATH. The old Install-Arani-Command.ps1 points at a development checkout.

## Build and sign

Run from a reviewed checkout. Use a new output folder for each build. The signing certificate must already be in the current user or machine personal store with access to its private key. Supply the timestamp URL from your signing provider.

~~~powershell
npm.cmd --prefix desktop run build
python tools/package_release.py release/arani.zip --wheel
./tools/New-AraniInstaller.ps1 -Directory release -Thumbprint $publisherThumbprint -TimestampServer $timestampUrl
~~~

Distribute Install-Arani.ps1 alongside arani.zip. The script contains the archive SHA-256. The optional wheel is separate and is outside this signature. Check the signer against a publisher thumbprint obtained independently before executing the script.

~~~powershell
$sig = Get-AuthenticodeSignature -LiteralPath ./Install-Arani.ps1
if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Thumbprint -ne $publisherThumbprint) { throw 'Untrusted release' }
./Install-Arani.ps1
./Install-Arani.ps1 -Action Status
./Install-Arani.ps1 -Action Run -CliArgs @('doctor')
./Install-Arani.ps1 -Action Run
~~~

Keep the launcher. Use the same absolute -Root on every call if overriding the default under LocalAppData\Arani\managed. Never install over a source checkout. Existing development profiles are separate.

## Upgrade and rollback

Close Arani and any independent workers. Back up the complete managed folder, including workspace and data. Verify the new installer as above and run it from its own release directory against the same root. Each install uses a separate directory. A successful dependency check, UI file check and CLI startup precede atomic activation. The launcher holds an exclusive session lock during use.

~~~powershell
./Install-Arani.ps1 -Action Rollback
./Install-Arani.ps1 -Action Status
~~~

Rollback swaps the active and previous releases after checking the previous installation. It restores that release's configuration and memory snapshot. Changes in the newer release remain in its directory. Workspace and data are shared through junctions. Rollback does not reverse database schema migrations. Restore a consistent offline backup if schemas are incompatible. Only immediate rollback is indexed. Older directories and unsuccessful staging attempts are retained. Avoid recursive cleanup through junctions.

## Qualification

Run ./tests/acceptance/installer.ps1 -Directory release against a newly packaged archive for a disposable unsigned test. The test creates Install-Arani-Dev.ps1 and a second fixture with a unique marker. Never distribute this development installer as a signed release. CI uses a fresh Windows runner with UV_NO_CACHE on manual and scheduled runs. A local test on a development machine cannot qualify pristine Windows or publisher trust.
