# Signing readiness — 2026-12-07

## Evidence for Microsoft SmartScreen review

- Product: Portall Display 4.72.25-beta.12-preview.3 (development only)
- Source commit: 6b872f983521f8d5f1b5afc1c99c82fbc255c9a6
- CI: https://github.com/youkorr/esphome_esp-video/actions/runs/47743840462
- Artifact: https://github.com/youkorr/esphome_esp-video/actions/runs/47743840462/artifacts/16026683602
- File: PortallSetup.exe, 2562360 bytes
- SHA256: 34aba9fd0b7341a4ec4165ce3ae8a275505e4335710d3e8b0c288ff0240b9675
- Downloaded artifact executable hash independently matched the bundled manifest.
- Observed report: Windows SmartScreen unrecognized application, not a named malware detection.
- The current installer imports an explicitly approved short-lived development
  certificate; it is not publicly trusted. The GUI uses opt-in mouse emulation.

Suggested review text: Portall Display is an open-source experimental client
for Home Assistant and ESP32-P4 displays. It creates a separate virtual monitor,
streams its content to a paired user-selected local add-on, and optionally
transmits selected audio and accepts touchscreen-to-mouse input. The installer
contains a development-signed UMDF/IddCx driver and requests explicit trust.
SmartScreen displays an unrecognized application warning. Please assess the
exact attached installer; we are not requesting that Windows security checks
be disabled. The repository and CI artifact above identify the build.

Submit the actual EXE using the software-developer route at
https://www.microsoft.com/en-us/wdsi/filesubmission . No submission ID yet.

## SignPath application preparation

https://signpath.org/apply.html ; terms: https://signpath.org/terms

Public source repository: https://github.com/youkorr/esphome_esp-video
Windows source directory: windows/PortallVirtualDisplay
Shared engine: tools/PortallDisplay.ps1
Build workflow: .github/workflows/portall-virtual-display.yml
Purpose: free/open-source Windows secondary-display companion for Portall.
Development artifact already available through CI; no public GitHub Release
was found at the audit date. A formal documented public release remains a gate.
The repository has mixed license notices, including original MIT and upstream
Apache-2.0 sources, Microsoft driver sample MS-PL and WebView2 redistributables.
Explicitly confirm the Windows source license scope and dependency eligibility
with the maintainer and signing provider. Do not claim all files are MIT.
Review upstream dependencies and do not sign third-party binaries as ours.
Existing policy and privacy drafts need owner approval; product metadata across
all first-party PE files needs harmonization. Confirm MFA and reviewers, manual
release approval, provider configuration, and verifiable provenance.
No application submitted, no credentials configured, no acceptance promised.

## Microsoft driver program

https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/hardware-program-register
https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/driver-signing-offerings

The project must determine its eligible legal identity, register through an
organization's Entra ID administrator, obtain an EV code-signing certificate,
accept applicable terms and complete verification before submitting drivers.
The display driver and optional kernel audio driver have separate validation
and signing needs. Review attestation/HLK/WHCP requirements for intended use.
Only a verified Microsoft-returned package can be used in a production build.
No purchases, registrations or legal agreements have been made.

## Production release gates

- [ ] Owner approves licensing, privacy and signing policy.
- [ ] Provider accepts project and signing identity.
- [ ] Harmonize first-party PE product/version metadata and verify provenance.
- [ ] Official driver catalog, signature and INF/DLL membership verification.
- [ ] Separate production installer, no development certificate installation.
- [ ] Clean Windows 11 VM and physical hardware security/upgrade/uninstall tests.
- [ ] Verified signed public release and SHA256; manual approval by owner.
- [ ] If SmartScreen warns, submit exact final artifact for review.
