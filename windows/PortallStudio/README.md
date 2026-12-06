# Portall Studio 0.2 — Design Lab

Independent portable Windows 11 x64 GUI. No driver installation, changes to
the existing Portall client, firmware, add-on, transport or main branch.

## Test

1. Extract the CI archive and launch PortallStudio.exe as a normal user.
   This preview executable is unsigned; verify its SHA-256 against the CI
   artifact. Do not disable Windows security protections.
2. On Accueil, choose Aperçu local. CPU and RAM work without the installed
   Portall client. GPU, VRAM, network, media and media controls require the
   already-installed compatible PortallMonitor.exe.
3. Open or use existing Portall Display, connect your ESP32-P4 in extended
   desktop mode (not duplicate). Choose Afficher sur Portall in Studio.
   Studio targets only a unique independent active PTL0001 monitor. Escape,
   double-click the dashboard header or close it from Studio.
4. Studio opens in the live widget editor. Check widgets in the library, drag a widget onto another in the preview to reorder, choose a profile. Choose Prism, Ocean, Sunset or Clair; customize the background, text and selected widget color. Select gauges, bars, curves or values. Curves contain up to 60 real measurements. The local and Portall dashboards use the same renderer.
   Studio does not automatically connect or change audio routing. Use the
   existing Portall client for its independent audio functionality.
5. Servers: enter HTTPS origin and a least-privilege read-only API token.
   Proxmox token field: user@realm!tokenid=secret; Unraid: API key; HA:
   long-lived access token. No redirects, no certificate bypass, no token
   persistence. A trusted certificate with matching hostname is required.
   Server data are queried only after Test or when auto-refresh is enabled.
   Unraid metrics/array query requires compatible API schema and permissions.
6. Applications: refresh the list or opt in to show the foreground app name.
   No third-party notifications are read and no windows are captured by Studio.

## Build from source

On a Windows machine with .NET Framework 4.8, in this directory:
run Build.ps1 with the normal allowed PowerShell policy. Alternatively run
the CI workflow and obtain the portable executable. No administrator needed.

## Limitations

This is a first test version. Actual Windows hardware testing is pending.
No native Windows notification listener, native Windows widget import,
temperature/fan/FPS monitoring, freeform resizing, saved profiles, or
automatic game profiles yet. Native notification access requires separate
Windows package/capability work and explicit user consent.
No claims of compatibility with every version of remote APIs are made.
