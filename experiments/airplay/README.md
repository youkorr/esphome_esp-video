# Portall AirPlay laboratory — phase 1

Original experimental receiver code, separate from Portall's released add-on.
This is **not yet an AirPlay receiver usable by an iPhone**. No Apple certification
or supported media feature is claimed. No UxPlay/RPiPlay source is bundled.

Implemented:
- Bounded HTTP/RTSP control parser and a binary-plist /info response.
- Optional DNS-SD discovery test with the existing Python zeroconf library.
- Explicit single-peer LAN access, localhost by default; no exposed listener
  unless explicitly launched. No secrets or request bodies in logs.
- Local H.264 fixture decoding with FFmpeg and Pillow JPEG encoding, latest-frame
  mailbox, and a test using Portall's existing secondary_display.Bridge.
- Refuse authentication, encrypted streams and playback until genuine protocol
  authentication and local authorization are implemented.

## Test

```sh
python -m pip install pillow zeroconf
# Install FFmpeg from the distribution's package manager.
python experiments/airplay/test_lab.py
PYTHONPATH=portall python -m airplay_lab.control
curl http://127.0.0.1:7260/info -o /tmp/portall-info.plist
```

Discovery experiment on a controlled LAN only, with the HA machine's actual
private IPv4 address and the test phone's IP. Use a unique locally administered
device ID per receiver; the sample value is for a single lab instance.

```sh
PYTHONPATH=portall python -m airplay_lab.control --bind 192.168.1.20 --peer 192.168.1.21 \
  --device-id 02:50:4F:52:54:01 --advertise
```

The optional `--apple-discovery-probe` instead advertises _airplay._tcp with
zero playback feature bits. An iPhone may ignore it, which is expected;
there is no guarantee it appears in Screen Mirroring. Do not run alongside a
public-facing service or expose the lab port to the internet. This is not a
production authentication mechanism.

## Roadmap / gates

1. Verify framing and discovery on modern iOS with device-owner permission.
2. Implement legitimate pairing and session authentication, with reviewed crypto
   libraries and explicit on-panel authorization. No fabricated credentials,
   Apple private keys, DRM circumvention or protected-content decryption.
3. Negotiate supported unprotected media streams, implement bounded video
   framing, timing and audio. Confirm compatibility on real iPhone/iPad/Mac.
4. Integrate a dedicated AirPlay bridge and launcher tile (not the Windows
   session); source ownership and teardown prevent cross-session leakage.
5. Benchmark on amd64/aarch64, preserve the current Windows audio and touch
   behavior, evaluate direct JPEG relay to P4 and hardware-assisted decode on HA.
6. Only then add opt-in add-on configuration and publish a new image version.

References (unofficial interoperability research, not source copied):
- https://openairplay.github.io/airplay-spec/service_discovery.html
- https://openairplay.github.io/airplay-spec/audio/rtsp_requests/get_info.html
- https://openairplay.github.io/airplay-spec/screen_mirroring/index.html

The P4 remains the JPEG/audio endpoint. No changes to main, existing add-on
configuration, Windows client, firmware, or production container image.

## Phase 2 — authenticated control and mirroring fixtures

- `pairing.py`: strict TLV8, HAP-style M1–M4 Pair Verify with ephemeral X25519,
  preauthorized Ed25519 controller and receiver identities, HKDF-SHA512, and
  ChaCha20-Poly1305. Per-direction encrypted control records (1024-byte cap).
  Invalid signatures, tags, replay, malformed TLV and unexpected states fail closed.
- `control.handle(..., verifier=...)`: lab-only authenticated RTSP transition.
  The CLI listener deliberately does not enable this option yet; tests provision
  their own ephemeral identities. No persistent pairing or enrollment implemented.
- `mirroring.py`: bounded plaintext 128-byte packet framing, avcC SPS/PPS,
  AVCC-to-Annex-B conversion, timestamp retention, IDR gating after configuration
  changes. Only base AVC configuration and documented fixture flags accepted.
- CI exercises a real encrypted socket exchange and generated H.264 through the
  mirroring packet parser and decoder. Still no claim of physical iOS compatibility.

Install the additional cryptography dependency and run:

```sh
python -m pip install cryptography pillow zeroconf
python experiments/airplay/test_phase2.py
````

References for protocol interoperability (no upstream receiver source copied):
https://openairplay.github.io/airplay-spec/pairing/hkp.html
https://openairplay.github.io/airplay-spec/screen_mirroring/stream_packets.html
https://support.apple.com/guide/security/communication-security-sec3a881ccb1/web

Next gate: actual enrollment with explicit on-screen approval, iPhone discovery
and negotiation traces, authenticated media transport and clock synchronization.
No protected-content handling, public LAN playback or stable add-on changes.

## Phase 3a — local Pair Setup and trusted-device storage

- `enrollment.py`: HAP Pair Setup M1–M6 with HAP-python 5.2.0's SRP-3072
  primitive, strict TLV8, HKDF-SHA512, ChaCha20-Poly1305 and Ed25519.
- 120-second local authorization window, maximum three SRP attempts per
  window, one successful enrollment; expiry, cancellation and reset fail closed.
- Stable per-instance receiver identity and key, private directory/file,
  atomic peer updates, no PIN on disk, no silent replacement of an existing key.
- `panel.py`: private loopback-only touch-friendly pairing page (standalone,
  not yet the Portall dashboard). Start/close window and forget all devices.
- A new TCP connection uses Pair Verify with the enrolled peers. Playback,
  FairPlay and unsupported setup variants remain rejected. No media feature
  bits are advertised. This is an eight-digit HAP lab code, not a validated
  four-digit iPhone AirPlay PIN flow.

```sh
python -m pip install HAP-python==5.2.0 cryptography pillow zeroconf
python experiments/airplay/test_enrollment.py
PYTHONPATH=portall python -m airplay_lab.panel --store ./airplay-lab-private
# Open http://127.0.0.1:7261/ locally, not from a LAN browser.
```

Only for a single lab process on Linux, not a production security boundary.
The private directory contains a receiver key; do not commit or share it.
The optional explicit LAN bind/peer and zero-feature Apple discovery probe
remain diagnostic only. The stable add-on and its disabled AirPlay switch are
unchanged until native iOS negotiation and media authorization are validated.
The tests use an independent synthetic SRP controller, not an actual iPhone.
Reference: https://github.com/apple/HomeKitADK/blob/master/HAP/HAPPairingPairSetup.c

## Beta.16 candidate

The canonical runtime modules now live in portall/airplay_lab/ (inside the
add-on Docker context). Test scripts remain here. The optional provisioned
receiver is controlled from Settings > Connections; it starts OFF, and offers
only discovery and pairing diagnostics. No native iOS playback advertised.
