# Portall Display for Windows — draft privacy notice

Scope: the Windows client and its optional widgets. This notice is a technical
draft for maintainer review before a public release. The Home Assistant add-on,
ESPHome firmware and third-party services have separate data flows.

Portall streams the selected independent virtual monitor to the paired Portall
add-on over authenticated TLS. It does not intentionally capture physical monitors.
The user's selected application or output audio may also be transmitted.
Optional touchscreen control sends input to the Windows desktop; the desktop
mouse is shared with the user and control is disabled by default.
The user chooses the add-on address. Pairing data is stored locally protected
with Windows DPAPI. Widget layouts and cached pictures are stored locally under
%APPDATA%\\Portall\\Widgets. Optional server integrations use user-configured
endpoints; their credentials are stored using DPAPI and are not sent to widget pages.
Widgets may request pictures from user-provided URLs or the chosen add-on,
and optional web content can contact the configured service. Consult those
services' privacy policies. WebView2 is a Microsoft runtime governed by its own
terms and privacy statement: https://privacy.microsoft.com/privacystatement.

The installer modifies the system by installing a virtual display driver and
creating a shortcut. Development installation explicitly requests machine-wide
trust of a test certificate. The intended production installer must not do so.
Uninstall the driver through Windows Installed apps; review and remove local
Portall configuration separately if no longer needed. Local logs may contain
server addresses, process names and technical information. Avoid sharing logs
containing private information.

Before approval, complete a full network/data-flow and dependency audit,
confirm retention and deletion behavior, and document any remaining external
connections. No claim of zero telemetry by every dependency is made.
