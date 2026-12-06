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

The separate CI builds the driver and monitor lifetime helper. The artifact
is for development and signing, **not an installable signed release**.
No Windows signing policy or Secure Boot settings are changed by Portall.
Driver signing and hardware/runtime validation are outstanding.

## After a properly signed package is available

On Windows 11 x64, install the trusted signed INF package with an elevated
PnPUtil invocation: pnputil /add-driver PortallVirtualDisplay.inf /install.
Do not install an unsigned or untrusted artifact. PortallMonitor.exe must
be next to PortallDisplay.ps1 (or pass -DriverHelper with its location).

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
