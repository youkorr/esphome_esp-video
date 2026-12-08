# Portall outbound iAP2 transport experiment

This uses the panel's already running Classic Bluetooth controller, not the
add-on server radio. It searches only the explicitly selected Bluetooth peer
for the phone-side iAP2 UUID, then attempts authenticated and encrypted
RFCOMM on the returned unambiguous channel. It sends a public six-byte
detection sequence, checks the response and disconnects. No automatic
Bluetooth inquiry, Apple CarPlay EIR, Wi-Fi handover, iAP2 session negotiation,
MFi provider, or native media reception is implemented. No credentials or raw
peer data are logged by this component. Existing Bluedroid GAP behavior
(including Just Works pairing) is unchanged; run on a trusted test setup only.
A phone may not expose its iAP2 service without CarPlay accessory discovery.

## Local experiment

Add `portall_carplay` to the same external_components list as `portall_bt` and
select the experimental branch until it is merged. Add:

```yaml
portall_carplay:
  id: carplay_lab
  portall_bt_id: dongle
```

Append to the existing text_sensor list:

```yaml
  - platform: template
    name: "Portall iAP2 test"
    entity_category: diagnostic
    update_interval: 2s
    lambda: 'return std::string(id(carplay_lab).state());'
```

Add a text field in Home Assistant (new top-level text block, or append):

```yaml
text:
  - platform: template
    name: "CarPlay Bluetooth peer (test)"
    id: carplay_peer
    optimistic: true
    mode: text
    min_length: 0
    max_length: 17
    restore_value: false
```

Append to the existing button list:

```yaml
  - platform: template
    name: "CarPlay iAP2 test"
    on_press:
      - lambda: 'id(carplay_lab).probe(id(carplay_peer).state);'
  - platform: template
    name: "Stop CarPlay iAP2 test"
    on_press:
      - lambda: 'id(carplay_lab).stop();'
```

Enter your own iPhone's Bluetooth address in Home Assistant, open Bluetooth
settings on the phone and press the test button. The address is for targeted
lab selection only, not a production configuration requirement. Do not run
normal Bluetooth pairing simultaneously. A timed-out pending operation cannot
be cancelled through the public IDF API; restart the panel before another test
if a probe reports timeout/blocked and refuses to start. An RFCOMM link or
iAP2 detect reply is not proof of Apple authentication. Test existing speaker
and HID connectivity after the experiment. No physical test is claimed by CI.

## Public references

- Apple WWDC17: https://developer.apple.com/videos/play/wwdc2017/717/
- Espressif SDP: https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/bluetooth/esp_sdp.html
- Espressif SPP: https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/bluetooth/esp_spp.html
- Public iAP2 observation and phone-side UUID: https://github.com/HaToan/carplay-wifi-extractor/blob/main/example/iap2/client/bluetooth.py
- Public description of the detection exchange: https://github.com/ethanpierce/polaroid-zink-printer-driver/blob/main/docs/PROTOCOL.md

## Beta.37 inbound test (preferred)

Replace the previous test button's lambda with `id(carplay_lab).discover();` (or create a separate template button) and keep the Stop button and diagnostic text sensor. The peer text field is not needed for this test. Press the discovery button, then open the iPhone Bluetooth settings and the Available Cars section in Settings / General / CarPlay. The panel retains its configured Bluetooth name. The lab asks Bluedroid to expose Wireless iAP and CarPlay UUIDs in its EIR and registers both SDP services on a secured listener. The window lasts 60 seconds, and closes on the first accepted RFCOMM connection. A phone may still not recognize these experimental records: no certified EIR or full iAP2 identification/authentication is claimed. Do not pair other devices during this window. Existing GAP Just Works behavior remains unchanged. If cleanup fails, reboot the panel before another test. Test speaker and HID again afterward.

Public interoperability reference for the service identifiers (protocol facts only, no source code copied): https://github.com/f-io/LIVI/blob/main/native/crates/livi-bt-host/src/sdp.rs

## Beta.39 SSP comparison

Add the following entries to the existing lists (do not duplicate YAML keys):

```yaml
text_sensor:
  - platform: template
    name: "CarPlay pairing code"
    update_interval: 1s
    lambda: 'return id(carplay_lab).pairing_code();'
text:
  - platform: template
    name: "Confirm CarPlay pairing code"
    mode: text
    min_length: 0
    max_length: 6
    optimistic: false
    set_action:
      - lambda: 'id(carplay_lab).confirm_pairing(x);'
```

Open HA controls before discovery. Start the existing test, choose the panel from the iPhone's CarPlay settings, and compare the two six-digit numbers. Only if they match, enter all six digits in the HA text control (including leading zeros), and confirm on the phone. The comparison expires after 25 seconds; the original discovery window is 60 seconds. Stop if codes differ or an unexpected device appears. The temporary code is visible to authorized HA clients and may be retained by HA history; exclude the sensor from recorder if desired. No numeric code is logged by the new module. The dashboard reports stages, not the code; confirmation currently lives in HA, not the Portall display UI. The test does not certify Apple's receiver authentication. A prior bond may avoid the comparison, and no new SSP success is claimed in that case. No transport watchdog timeout change was made; the HCI 041c trace distinguishes sending, Command Status, and completion.

## Beta.40: SDP/EIR byte order

SDP record creation and service search now use canonical UUID bytes. The optional CarPlay build normalizes only the two accessory UUIDs in HCI Write EIR 128-bit UUID fields; the original buffer is not modified and the normalized command is kept in the HCI recovery ledger. The workaround is idempotent and preserves other UUIDs. SDP logs report L2CAP channel setup, PDU type, known UUID matches (mask 1=Wireless iAP, 2=CarPlay, 4=phone, 8=reversed known UUID), and response metadata for complete unfragmented packets only. No raw payloads or credentials are logged. The explicit discovery window is now 180 seconds; code confirmation still expires after 25 seconds. No YAML changes from beta.39. This is not a full CarPlay session or MFi implementation.

## Beta.41: separate authentication and numeric approval

The initial GAP success is recorded as `bt_authenticated`, not numeric approval. A second comparison for that same peer still requires the actual matching phone code. If the phone does not display a code, do not enter the HA code alone. A prior bond can reach the authenticated/encrypted RFCOMM listener without a fresh comparison. Logs include local/remote IO capability, OOB and authentication requirements, SSP completion status and key type, never the key. These diagnostics do not prove that the phone will display a second prompt.

Optional button (append to the existing list):

```yaml
button:
  - platform: template
    name: "Forget last CarPlay peer"
    on_press:
      - lambda: 'id(carplay_lab).forget_peer();'
```

Stop the lab and wait for cleanup before pressing. The button targets only the most recent peer observed during the current boot. It refuses to delete remembered or currently active A2DP/HID peers; it does not enumerate or erase all bonds. Wait for the removal completion log, then forget the panel on the phone and retry. After reboot, observe a peer again before using this button. Automatic CarPlay reconnection and Apple's accessory authentication are not implemented.


## Beta.42 dashboard controls

Open the CarPlay tile on the selected panel. Use the existing template entities
from the fixture: CarPlay pairing code, Confirm CarPlay pairing code,
Discover CarPlay fixture (or Discover CarPlay / CarPlay discover),
Stop iAP2 fixture (or Stop CarPlay iAP2 test / Stop CarPlay), and
Forget last CarPlay peer (or Forget CarPlay device). If your discovery button
has a different name, rename it to Discover CarPlay and keep
`id(carplay_lab).discover();`. Do not substitute the outbound probe.
Exact entity suffixes inside the verified ESPHome config entry only are used.
Restart the add-on after adding entities if needed. The comparison appears
automatically while the CarPlay page is open; type the iPhone's six digits,
including leading zeros, then explicitly confirm on both sides. Refuse stops
the lab. Forget requires cleanup and remains subject to firmware protection.
A service acknowledgement is not proof of successful pairing. No global
navigation or Apple session is implemented.


## Beta.43 visual numeric comparison

The CarPlay page now shows the current six-digit comparison in a compact
full-screen dialog. Only if the iPhone shows the identical code, press
Codes match on the panel and confirm on the phone. No typing is necessary.
Never press Codes match for an unseen or different code. The exact displayed
code is still sent to the existing HA text action and rechecked against the
live state and the firmware's 25-second deadline. Diagnostics are collapsed
by default. Bluetooth pairing and detection do not establish an Apple CarPlay
session; no MFi or Wi-Fi handover is implemented.


## Beta.44 link synchronization

The physical beta.41 test established encrypted RFCOMM and a successful iAP2
detection response. Incoming experiments now attempt v1 SYN/SYN-ACK/ACK,
then observe one validated control frame. Limits: 512-byte frame, one
outstanding packet, three SYN transmissions, six-second synchronization and
ten-second first control timeout. Only standard SYN-ACK and one complete
control message are supported; no full reliable transport or fragmented
control-message reassembly yet. The outgoing test remains detect-only.
If the phone requests an accessory authentication certificate (0xAA00),
the UI reports auth_required. No certificate, signature or identity is
fabricated. The bounded test ends after link ACK; Apple authentication and
Wi-Fi handover remain separate work requiring a supported MFi provider.
The close callback is awaited before SDP/server teardown. Hardware testing
is required, particularly for negotiated receive sizes and phone behavior.

Public interoperability references (independently implemented framing):
- https://developer.apple.com/videos/play/wwdc2017/717/
- https://gist.github.com/JJTech0130/78527c600f7b4d0a7aeb294eab06d8ba
- https://wiomoc.de/misc/posts/mfi_iap.html
- https://mfi.apple.com/faqs/
