# Code signing policy (proposed, not yet approved)

Portall Display is a community-developed Windows client for a user-selected
ESP32-P4 display connected to a Home Assistant Portall add-on.
The development artifacts are self-signed and are not Microsoft-certified.
SignPath Foundation signing is being evaluated; no affiliation or approval is claimed.

## Proposed roles

- Repository owner and proposed signing approver: [youkorr](https://github.com/youkorr).
- Authors and reviewers: repository owner and explicitly authorized maintainers.
- Before production signing: confirm team membership, MFA on both services,
  review requirements and manual approval for each release.

## Release controls

Every production binary must be built from identifiable reviewed source in CI.
Use a verified publisher identity, matching product metadata, trusted timestamp,
and a verified SHA256 manifest. Only the project's own binaries may be submitted
for its signature; third-party redistributables retain their own signatures.
No signing credentials are stored in Git. Production builds must fail closed
if a required signature, driver catalog membership or approval is missing.
Production installation must not import a development root certificate.

[Privacy notice](PRIVACY.md) · [Release requirements](PRODUCTION-SIGNING.md)
