# Portall native AirPlay reference 0.1

Independent, local-only experiment. UxPlay (Debian trixie package, GPL-3.0-or-later)
provides the real AirPlay/RAOP server, native random four-digit PIN and media
decoding. Portall's own MIT code is not replaced or linked against UxPlay.
No UxPlay source or binary is vendored here. This Docker image is built locally
for testing, not published. Debian package source:
https://packages.debian.org/source/trixie/uxplay

## Test with Home Assistant

Copy this directory into the local HA add-ons directory as
`portall_airplay_reference` (usually /addons/portall_airplay_reference).
Refresh the local add-on store, install **Portall AirPlay Reference** and start
it manually. Disable the old Portall AirPlay Lab during the experiment.
No phone IP or HA IP is entered. The local name defaults to Portall-reference.

Add a temporary URL `http://127.0.0.1:7262/` to the selected Portall launcher,
then open it on the panel. This URL is served on the shared HA host loopback
and is not reachable from an ordinary LAN browser. Select Portall-reference
in the iPhone's Screen Mirroring menu. The local page displays the native
PIN art when requested, then shows video from the private Xvfb display.
Check audio-output discovery separately; audio is decoded into a private
PulseAudio sink, not yet forwarded to the ESP32-P4. Do not use for protected
content. This is a manual test viewer, not the final automatic dashboard flow.

## Ordinary Linux Docker

```sh
docker build -t portall-airplay-reference .
docker run --rm --network host --name portall-airplay-reference portall-airplay-reference
```

Open http://127.0.0.1:7262/ on that Linux machine or in a Portall browser
running on the same host. Stop the container after the test.

The reference uses the unique lowest-metric IPv4 default interface for Avahi;
the UxPlay process itself may listen on wildcard addresses. Use only a trusted
LAN with host firewall restrictions; do not forward ports or expose to VPN,
guest networks or Internet. TCP/UDP 35000-35002 and mDNS UDP 5353 are used.
This is not a hardened production service.

## Validation gates

CI builds a local image, exercises state/stream parsing and checks that the
running reference advertises both native services via independent DNS-SD.
Only a real iPhone can establish end-to-end compatibility. If discovery works,
the next step is a separate Portall adapter for automatic navigation,
authorization events, JPEG/audio routing and restoration on disconnect.

## Discovery troubleshooting

The CI now uses host networking for the reference receiver and a separate observer on a disposable bridge. It first inspects Avahi's actual records, then checks multicast and TCP reachability from the peer. The bridge-only multicast-snooping adjustment is a CI fixture and is not applied on Home Assistant. The alternative experimental UxPlay 1.74 internal mDNS responder is documented upstream, but this experiment retains Debian's 1.71 package to isolate the networking change.

References: https://github.com/FDH2/UxPlay/blob/master/README.md (Avahi/DNS_SD troubleshooting), https://docs.docker.com/engine/network/drivers/host/ and https://github.com/DaCHack/UxPlay-docker (host-network example).
