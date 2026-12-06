# Portall Display for Windows 11 x64 — development only

Derived from Microsoft Windows-driver-samples IddCx sample at commit
bc620750290b6bd463a8168ade5e54255ab9cac7. See LICENSE-MS-PL.txt.

Download the PortallSetup-x64-TEST-SIGNED artifact from the successful
GitHub Actions run. Extract its single PortallSetup.exe. The CI summary
publishes the SHA256 of the entire executable for independent verification.
The executable is self-signed, not Microsoft-certified. If Windows policy
blocks it, stop; do not bypass the block. Only use on a dedicated test PC/VM.

Double-click setup, accept UAC and explicitly consent to the displayed
development certificate. It installs the embedded signed driver using
PnPUtil, replaces identifiable older Portall packages (never forced),
and creates a desktop shortcut. It does not alter Secure Boot, HVCI,
execution policy or driver signature enforcement. The certificate is
trusted machine-wide and valid 30 days; production signing is outstanding.
Use Settings > Apps > Installed apps > Portall Display (test) to remove
the driver and its recorded certificate. The running uninstaller EXE remains.

Open Portall Display from the desktop as a normal user. Enter the server
address and click Connecter. Approve the Windows UAC prompt for the installed
monitor helper (SwDeviceCreate requires Administrator access). The network
worker itself remains unelevated. Compare the pairing code if requested, and approve
on the selected ESP32-P4. The client uses the existing PD02 TLS engine,
selects only the independently active PTL0001 display, and never falls back
to capturing a physical display. Disconnect stops the worker and its monitor.
No PowerShell console or commands are needed. Existing pairing is retained.

The previous physical test showed a started adapter but no PTL0001 monitor.
The candidate IddCx fix uses the local-console sample's HDMI connector
type and propagates initialization failures. CI verifies build, signature
and payload integrity; physical monitor activation and GDI capture are not
yet verified. The IddCx swapchain is consumed but direct GPU frame export
is not implemented. Add-on and firmware are unchanged.

The first GUI diagnostic identified HRESULT 0x80070005 from SwDeviceCreate.
The client now elevates only the installed helper through UAC. The helper
returns its HRESULT to the client and releases the monitor when the worker
exits. To diagnose actual device activation with the standalone diagnostics
EXE, run that tool as administrator; it does not change Windows policies.

Physical test confirmed an active independent PTL0001 (DISPLAY9) with
administrator permissions. The headless GUI worker subsequently stalled
waiting for a monitor. This revision polls fresh Win32 EnumDisplayMonitors
and GetMonitorInfo instead of the WinForms Screen.AllScreens cache in
extended mode. The selection rejects primary, ambiguous and overlapping
sources, logs changing topology, and rechecks before and after each capture.
Physical runtime validation of this candidate fix and video capture is pending.

## Illustrated setup and production signing

The graphical installer now uses a native WinForms wizard with original
vector artwork, explicit development-certificate approval, progress and
completion/error pages. It never silently installs a certificate or changes
Windows security policy. Graphics are compiled into the executable; no
third-party UI dependencies or web downloads are needed at install time.

The TEST-SIGNED artifact is still not for general distribution. A stable,
publicly trusted signing identity and a verified driver release are required.
See PRODUCTION-SIGNING.md. Do not equate SmartScreen reputation with a
malware detection or a successful CI build with a Microsoft approval.

The first successful extended-display report confirmed PTL0001, but the
user reported an invisible cursor and difficulty moving windows to Portall.
The client now overlays the actual visible Win32 cursor before JPEG encoding,
using screen-relative coordinates and the cursor hotspot, and releases GDI
resources on each frame. Physical validation is required. To isolate desktop
placement from pointer rendering, select a test window and use Win+Shift+Right
until it reaches the Portall display. Windows display settings can arrange
the displays. No input injection or driver change is introduced.

4.72.21 introduces PD03 for extended desktop geometry. Update the add-on
before connecting this client. PD02 mirror clients remain compatible.
The server sends authenticated native logical panel dimensions; Windows
mode switching targets only PTL0001 and tests the requested mode first.
Hardware verification of resolution switching is pending.

PD03 runtime test: panel geometry negotiation returned 1280x800, but Windows
reported a 1024x640 capture rectangle and the client aborted on mode-switch
confirmation. Capture now uses PerMonitorV2 DPI awareness and prints both
physical display mode and capture rectangle. It selects a mode actually
reported by EnumDisplaySettingsEx and retains a stable independent Portall
monitor if the exact mode cannot be confirmed. No server, driver or firmware
changes in this client-only fix. The 125% DPI hypothesis requires real PC
confirmation; the logged native mode and capture rectangle distinguish it
from a Windows source-mode choice.

4.72.22 (PD04): update add-on and Windows client together. The virtual monitor
stays attached while the selected panel is away from its secondary-display
page; capture and JPEG transport pause and automatically resume. Control
heartbeats remain. The notification-area icon supports restore, connect,
disconnect and quit. Dedicated multi-size ICO is built from original vector
artwork. Existing driver and firmware sources are unchanged.
