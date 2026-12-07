# Portall Display for Windows 11 x64 — development only

Derived from Microsoft Windows-driver-samples IddCx sample at commit
bc620750290b6bd463a8168ade5e54255ab9cac7. See LICENSE-MS-PL.txt.

Download the PortallSetup-x64-TEST-SIGNED artifact from the successful
GitHub Actions run. Extract PortallSetup.exe and its SHA256 verification file.
The CI summary also publishes the SHA256 of the entire executable for independent verification.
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

## Portall Widgets

A board of widgets laid out on the main screen and shown on the Portall
screen, the way Wallpaper Engine shows a wallpaper there. Open it with the
**Widgets** button (or the tray menu). Opening the editor once keeps a first
board; from then on it appears on the Portall screen whenever that screen
exists.

- **The editor** (main screen): a catalogue of what Windows reports about
  this PC (processor, graphics card, memory, every fixed drive, network,
  what plays, the volume of each program, the busiest programs, a clock),
  the servers added to it (Unraid, Proxmox), and text, a picture or a web
  page. Drag one onto the board, move it, resize it from its handles; it
  snaps to a 10-pixel grid and to the edges of its neighbours (hold Alt to
  place it freely). Several pages, undo and redo, arrows to nudge, Delete to
  remove. Every change is saved at once and reaches the panel.
- **The board** (Portall screen): a borderless window covering that screen.
  *Fond d'écran* keeps it below every other window, so a window dragged onto
  the Portall screen goes over it; *Au-dessus de tout* keeps it on top;
  *Masqué* takes it away. It never takes the keyboard focus. While the panel
  shows something other than the PC desktop, it stops asking for data.
- **Servers**: Unraid 7.2 or later (its built-in GraphQL API; before 7.2, the
  Unraid Connect plugin) with an API key, Proxmox with an API token. The key
  is kept encrypted by Windows for this user (DPAPI) in
  `%APPDATA%\Portall\Widgets\servers.json` and never handed to a page. A
  server's own self-signed certificate is accepted once, when the server is
  added, and its fingerprint kept: a different certificate later is refused.
- **Bureau / Widgets on the panel**: touching the secondary display brings up
  **Accueil** at the top with **Bureau** beside it, which puts the board away
  and shows the plain Windows desktop; there it reads **Widgets** and brings
  the board back. The window tells the add-on what the Portall screen shows
  (PD06), through the worker's standard input once it is connected.
- **The panel's touch**, like an Android home screen: a tap presses the
  button under it, a drag that starts on a slider moves it, and a sideways
  swipe turns the page. A swipe to the right on the first page shows the
  Windows desktop; a swipe to the left there brings the widgets back. The
  touches ride on the picture's own connection (PD05) and need the add-on
  from 4.72.25-beta.4. The desktop takes no touch: nothing moves the PC's
  own mouse. In *Fond d'écran* mode a program's window over the board keeps
  its spot.
- **Pictures** for a page's background or a picture widget: **Image…** opens
  a chooser with what was downloaded on the screens (the add-on's Files tile,
  asked over port 7253 with the same pairing as the picture), a field for an
  image's link, which is downloaded once, and **Depuis ce PC…**.
- **Temperatures**: an NVIDIA card's, from its own driver (nvml.dll). Windows
  has no standard way to read a processor's temperature, and nothing is
  installed to get one, so none is shown.

The pages are drawn by Microsoft's WebView2 runtime, which Windows 11 carries
and updates itself; the SDK's two libraries and its loader ship beside
PortallDisplay.exe (BSD-style licence, `LICENSE-WebView2.txt`). The layout is
`%APPDATA%\Portall\Widgets\layout.json`, pictures are copied into
`%APPDATA%\Portall\Widgets\files`.

Checked without Windows: `tools/checkwidgets.py` drives both pages in
Chromium with a stand-in host; `tools/checkwidgetshost.py` compiles the host
with Mono and asks stand-in Unraid and Proxmox servers and the add-on's own
listener for the downloads; `tools/checkpanelinput.py` carries touches from
the real Écran secondaire page to a PD05 client. Not yet seen on a Windows PC
or a panel.

## Windows preview.3 (add-on beta.11 compatible)

The Home tab contains connection status, widgets, audio and explicit opt-in
for touchscreen-to-mouse control. Advanced transport options and diagnostics
are separate tabs. The last connected server address (not credentials) is
remembered in the current user's registry; no connection starts automatically.
The shared Windows mouse is used only for the verified independent Portall
monitor. Native touch injection has been removed. The touch permission resets
when disconnecting. Existing pairing and widget files are unchanged.

The app and installer remain development-signed. An antivirus malware/PUA
verdict must be distinguished from an unrecognized-publisher prompt. Stop on
an actual detection and record the detected filename, threat name, and SHA256.
Submit the exact file for official review at
https://www.microsoft.com/en-us/wdsi/filesubmission as a software developer.
Do not add antivirus exclusions or weaken security settings. A production
signature requires a verified publisher identity; see PRODUCTION-SIGNING.md.

## Code signing policy and privacy

Read [Code signing policy](CODE-SIGNING-POLICY.md) and [Privacy notice](PRIVACY.md).
Current CI artifacts are development-only, not production releases.
The [release readiness dossier](SIGNING-READINESS.md) records the remaining gates.
