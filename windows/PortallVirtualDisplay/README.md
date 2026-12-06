# Portall Virtual Display — development build

This is a **Windows 11 x64** indirect display driver, derived from Microsoft's
IddCx sample at commit bc620750290b6bd463a8168ade5e54255ab9cac7:
https://github.com/microsoft/Windows-driver-samples/tree/bc620750290b6bd463a8168ade5e54255ab9cac7/video/IndirectDisplay

The adapted driver source is distributed under the Microsoft Public License
(see LICENSE-MS-PL.txt). No endorsement by Microsoft is implied.

## Scope

One software monitor, distinct hardware ID PortallVirtualDisplay and EDID
PTL0001; advertised 1280x800, 800x1280 and 1024x600 at 60 Hz. Windows may
choose another orientation/mode; 60 Hz is a monitor mode, NOT streaming FPS.
The IddCx swapchain is consumed by the sample loop. Video capture for this
first integration remains the interactive user's GDI desktop capture.
Whether that capture works on this indirect monitor must be tested on a real
Windows system; direct GPU frame export is not implemented.

The separate CI produces an unsigned artifact and a TEST-SIGNED artifact.
The latter uses a fresh, 30-day, non-exportable development key on the CI
runner. The catalog is signed and INF/DLL membership is verified; the
installer script, client script and helper are signed too. Only the public certificate is
published. This is NOT a Microsoft-certified release.

## Development installation (dedicated test PC/VM only)

Download the TEST-SIGNED artifact from the successful GitHub Actions run.
Copy the certificate SHA256 independently from that run's summary (not from
the ZIP). Extract the archive. Review the installer source, then open
Windows PowerShell as administrator under your own user account, enter the
extracted directory. On machines with RemoteSigned or AllSigned, the signed
installer itself cannot run until its self-signed publisher is trusted.
Bootstrap trust using interactive PowerShell commands, not by bypassing
execution policy or running an unsigned bootstrap script. Replace the
SHA256 placeholder with the independently copied value from the CI run:

```powershell
$expected = '<64_HEX_FROM_CI_SUMMARY>'
$cer = (Resolve-Path .\PortallDevelopment.cer).Path
if ($expected -notmatch '^[0-9A-Fa-f]{64}
then stages the package using PnPUtil and copies the two client files to
your home directory. If staging fails, it removes any trust entries it
added itself. Certificates added during the interactive bootstrap are not
removed automatically; remove those matching trust entries manually if
installation fails or is cancelled. No execution policy, Secure Boot, HVCI, BCD or driver enforcement
settings are changed. If Windows policy rejects the package or refuses
to load the device, STOP; a Microsoft-signed release or an appropriately
configured dedicated driver-testing environment is needed.

After a successful test, close the client, uninstall the specific Portall
OEM driver package using PnPUtil (identify the correct oemNN.inf with
pnputil /enum-drivers), then remove ONLY the matching test certificate from
Cert:\LocalMachine\Root and Cert:\LocalMachine\TrustedPublisher using its
reported thumbprint. Never remove unrelated trust entries.
Hardware/runtime validation and production signing are still outstanding.

The first physical PC test confirmed successful PnP staging and a started
Display-class adapter, but no PTL0001 monitor was present. The next revision
uses the local-console sample's HDMI connector type, propagates IddCx
initialization/arrival failures, and cleans up the monitor context. This is
a candidate fix, not a verified runtime result. The PTL0001 EDID is unchanged.
If the monitor is still absent, collect IddCx WPP traces using Microsoft's
indirect-display-debugging instructions; do not change security policies.
PortallMonitor.exe must be next to PortallDisplay.ps1 (or pass -DriverHelper).

From the interactive desktop run:
powershell -NoProfile -File .\PortallDisplay.ps1 -Server 192.168.1.30 -Extend

Choose Extend in Windows display settings (Win+P) if needed. The client
waits for the Portall-only active secondary display, rejects a primary or
shared source and does not fall back to another monitor. Drag a window to
the new monitor. Ctrl+C stops streaming; the helper's software device
lifetime is bound to the PowerShell process. Manual mode without --parent
ends when X is pressed. An existing mirror client still works without
-Extend. The existing PD02 TLS pairing and server are unchanged.

If capture is black or the monitor is not detected, report the error rather
than disabling security settings. A real Windows installation test is
required before distribution.
 -or (Get-FileHash -LiteralPath $cer -Algorithm SHA256).Hash -ne $expected) { throw 'Certificate hash mismatch' }
$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($cer)
if ($cert.Subject -notlike 'CN=Portall Development CI *' -or $cert.HasPrivateKey -or $cert.NotBefore -gt (Get-Date) -or $cert.NotAfter -le (Get-Date)) { throw 'Unexpected certificate' }
$eku = @($cert.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.37' })
if ($eku.Count -ne 1 -or $eku[0].EnhancedKeyUsages.Count -ne 1 -or $eku[0].EnhancedKeyUsages[0].Value -ne '1.3.6.1.5.5.7.3.3') { throw 'Not restricted to code signing' }
$installerSig = Get-AuthenticodeSignature .\Install-Portall.ps1
if (-not $installerSig.SignerCertificate -or $installerSig.SignerCertificate.Thumbprint -ne $cert.Thumbprint -or $installerSig.Status -in @('NotSigned','HashMismatch','NotSupportedFileFormat','Incompatible')) { throw 'Unexpected installer signature' }
```

Only after reviewing the script and explicitly accepting machine-wide
trust of this exact development certificate on a dedicated test machine,
run the following as a single block. It rolls back newly imported
certificates if the installer signature is not valid. No private key is
installed.

```powershell
$added = @()
try {
    foreach ($store in @('Root','TrustedPublisher')) {
        $path = "Cert:\LocalMachine\$store\$($cert.Thumbprint)"
        if (-not (Test-Path -LiteralPath $path)) {
            Import-Certificate -FilePath $cer -CertStoreLocation "Cert:\LocalMachine\$store" -ErrorAction Stop | Out-Null
            $added += $path
        }
    }
    $sig = Get-AuthenticodeSignature .\Install-Portall.ps1
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Thumbprint -ne $cert.Thumbprint) { throw 'Installer signature invalid' }
} catch {
    foreach ($path in $added) { Remove-Item -LiteralPath $path -ErrorAction Continue }
    throw
}
```

Then execute the now-trusted installer:

```powershell
.\Install-Portall.ps1 -ExpectedCertificateSha256 $expected
```

The script checks the exact certificate and CMS signature and asks for
explicit consent before driver installation. The script verifies the
catalog and signed client/helper,
then stages the package using PnPUtil and copies the two client files to
your home directory. If staging fails, it removes any trust entries it
added. No execution policy, Secure Boot, HVCI, BCD or driver enforcement
settings are changed. If Windows policy rejects the package or refuses
to load the device, STOP; a Microsoft-signed release or an appropriately
configured dedicated driver-testing environment is needed.

After a successful test, close the client, uninstall the specific Portall
OEM driver package using PnPUtil (identify the correct oemNN.inf with
pnputil /enum-drivers), then remove ONLY the matching test certificate from
Cert:\LocalMachine\Root and Cert:\LocalMachine\TrustedPublisher using its
reported thumbprint. Never remove unrelated trust entries.
Hardware/runtime validation and production signing are still outstanding.
PortallMonitor.exe must be next to PortallDisplay.ps1 (or pass -DriverHelper).

From the interactive desktop run:
powershell -NoProfile -File .\PortallDisplay.ps1 -Server 192.168.1.30 -Extend

Choose Extend in Windows display settings (Win+P) if needed. The client
waits for the Portall-only active secondary display, rejects a primary or
shared source and does not fall back to another monitor. Drag a window to
the new monitor. Ctrl+C stops streaming; the helper's software device
lifetime is bound to the PowerShell process. Manual mode without --parent
ends when X is pressed. An existing mirror client still works without
-Extend. The existing PD02 TLS pairing and server are unchanged.

If capture is black or the monitor is not detected, report the error rather
than disabling security settings. A real Windows installation test is
required before distribution.
