# Portall Windows — release trust requirements

## Current state

CI uses a short-lived, self-signed development certificate. A valid local
Authenticode signature does not establish Microsoft SmartScreen reputation.
The installer asks for explicit machine-wide trust only on a dedicated test
PC/VM. No official signing credentials or Microsoft Partner Center account
have been configured for this project. The public release is blocked on this
work; do not rename a TEST-SIGNED artifact as a production release.

## Application and installer

1. Confirm repository license, project ownership and eligibility for
   SignPath Foundation (free for eligible open-source projects):
   https://signpath.org/terms
   Alternatively evaluate Microsoft Artifact Signing public trust profiles:
   https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options
2. Complete identity verification with the signing provider. Keep signing keys
   with the provider, never in the repository or downloadable artifacts.
3. Sign the client, helper and installer with the approved stable identity and
   trusted timestamp. Verify signature chain, publisher and expected artifact
   hashes in CI. Do not publish if any verification fails.
4. Sign the installer last, after embedding the final signed payload. Publish
   the final installer SHA256 and link it to the exact source commit.
5. Submit the final signed EXE for Microsoft analysis if SmartScreen still
   warns or Defender reports a suspected false positive:
   https://www.microsoft.com/en-us/wdsi/filesubmission
   SmartScreen reputation is not guaranteed by signing alone.

## IddCx driver

Evaluate Microsoft Hardware Developer Program registration, EV signing
requirements, attestation eligibility and WHCP/HLK testing for this UMDF/IddCx
package. Use the actual Microsoft-returned catalog and verify the exact INF
and DLL membership; do not modify these binaries after signing.
https://learn.microsoft.com/windows-hardware/drivers/dashboard/code-signing-reqs
https://learn.microsoft.com/windows-hardware/drivers/dashboard/driver-signing-offerings

The production installer must be a separate fail-closed build that requires
the officially signed payload and must not import a development certificate
into Root or TrustedPublisher. Test it on a clean Windows 11 x64 VM and on
physical PCs with default SmartScreen, Secure Boot and HVCI settings. Test
install, upgrade, connect, disconnect and uninstall before public release.

Never add Defender exclusions, disable security features, suppress warnings
or change boot/signature policy. No Microsoft submission or signing-provider
application has been made yet.
