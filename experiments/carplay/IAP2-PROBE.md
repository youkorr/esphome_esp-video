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
