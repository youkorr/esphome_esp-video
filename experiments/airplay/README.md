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
python experiments/airplay/control.py
curl http://127.0.0.1:7260/info -o /tmp/portall-info.plist
```

Discovery experiment on a controlled LAN only, with the HA machine's actual
private IPv4 address and the test phone's IP. Use a unique locally administered
device ID per receiver; the sample value is for a single lab instance.

```sh
python experiments/airplay/control.py --bind 192.168.1.20 --peer 192.168.1.21 \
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
