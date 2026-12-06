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
address, click Connecter, compare the pairing code if requested, and approve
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
