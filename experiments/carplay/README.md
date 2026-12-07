# Portall CarPlay lab — phase 1 (not an Apple receiver)

Independent experiment. No production add-on files, ports, radio settings or ESPHome firmware are changed. This does not advertise an Apple accessory, pair an iPhone, or implement CarPlay authentication. Only an authorized backend can deliver a real session.

## Design

iPhone -> authorized CarPlay backend (wireless or USB) -> decoded video + audio -> Portall -> ESP32-P4. Return normalized touch input to the backend. Reuse the existing browser profile/display transport, panel audio and JPEG/PPA path initially. Later evaluate H.264 hardware decode and direct framebuffer transport with measured results. No simulated mode can become a real authenticated session.

Apple's wireless head-unit requirements include Bluetooth pairing, Wi-Fi AP, iAP2 and accessory authentication; see [Apple WWDC17](https://developer.apple.com/videos/play/wwdc2017/717/) and [MFi](https://mfi.apple.com/faqs/). A VM's Ethernet adapter alone is insufficient to provide these radio capabilities. Do not copy or emulate private keys, certificates, or proprietary Apple implementations.

Two backend candidates:
- Native: approved MFi hardware and Apple-authorized stack; research [LIVI](https://github.com/f-io/LIVI) as a separate GPL-3.0 process (verify license and hardware requirements before integration).
- Optional USB: a compatible CarPlay receiver adapter (e.g. CPC200-CCPA, not a generic wired-to-wireless converter) passed to the HA VM; [node-CarPlay](https://github.com/rhysmorgan134/node-CarPlay) is a protocol reference. Not a mandatory dependency. Do not alter adapter firmware.

Neither backend is bundled or implemented in this phase.

## Run

```sh
cd experiments/carplay
python3 preflight.py
python3 -m unittest -v
```

Preflight is read-only and reports counts and potential adapter visibility; no serial numbers, MAC addresses, SSIDs, credentials or external network access. Run in the HA host/VM and later in the add-on environment to distinguish USB passthrough from container permissions. Wi-Fi visibility is not proof of AP mode, Bluetooth visibility is not proof of pairing support, and adapter VID/PID is not proof of compatibility. No MFi check is claimed.

The session contract has explicit simulator-only mode, generation fencing, latest-only bounded JPEG storage, finite normalized touch coordinates, bounded queue with overflow cancellation, and disconnect clearing. No real audio/mic or protocol pairing yet. Phase 2 adds an isolated loopback-only browser listener.

## Phase 2 — interactive browser bench

```sh
python3 -m pip install -r requirements.txt
python3 viewer.py --width 1280 --height 800 --fps 30
```

Open http://127.0.0.1:7270/ on the same host. The generated JPEGs are real JPEG images but depict a deliberately labeled simulator, not Apple's interface. The browser maps pointer coordinates onto the fitted image, posts normalized events, and the simulator changes screens in response. The display reports measured simulator render rate and consumed input events; these are not ESP32-P4 FPS. The local listener rejects cross-origin requests and unexpected Host headers. It is not exposed on the LAN, advertised by Bonjour, or installed in the add-on. Single local viewer only. Tests exercise actual HTTP frame reads and touch requests.

Native wireless feasibility: [Apple's documented hardware requirements](https://developer.apple.com/videos/play/wwdc2017/717/) and [LIVI's authentication requirements](https://f-io.github.io/LIVI/) confirm Bluetooth, Wi-Fi AP and MFi are relevant; [node-CarPlay](https://github.com/rhysmorgan134/node-CarPlay) offers a separate USB adapter route. Backend selection remains open. No vendor binary or protocol implementation is imported.

## Next milestones

1. Confirm hardware and choose an authorized backend; validate actual iPhone discovery and pairing on an isolated bench.
2. Connect backend H.264 decoder and audio sink to Portall with measured latency and frame pacing; separate radio link from HA LAN.
3. Add optional CarPlay application tile and receiver toggle (off by default); test AirPlay/secondary-display coexistence, wake/sleep, screen rotation, audio route, touch mapping, and disconnect/reconnect.
4. Add microphone/Siri only with deliberate permission and session lifetime; never claim vehicle-grade, safety, navigation or certification support from desktop bench results.

Target 1280x800 landscape first (Guition/Tab5), then arbitrary panel dimensions. 30 fps initial target, 60 fps optimization only after measurement. No physical or driver-facing vehicle use until appropriate validation.
