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
client script and helper are signed too. Only the public certificate is
published. This is NOT a Microsoft-certified release.

## Development installation (dedicated test PC/VM only)

Download the TEST-SIGNED artifact from the successful GitHub Actions run.
Copy the certificate SHA256 independently from that run's summary (not from
the ZIP). Extract the archive. Review the installer source, then open
Windows PowerShell as administrator under your own user account, enter the
extracted directory and run:

```powershell
.\Install-Portall.ps1 -ExpectedCertificateSha256 <64_HEX_FROM_CI_SUMMARY>
```

Replace the placeholder with the actual SHA256. The script checks the exact
certificate and CMS signature before asking for explicit consent to add
the test certificate to the machine Root and TrustedPublisher stores.
This changes machine-wide certificate trust, so use a dedicated test
environment. The script verifies the catalog and signed client/helper,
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
