## 4.72.25-beta.44 — bounded iAP2 link synchronization

- Incoming RFCOMM lab now attempts v1 SYN/SYN-ACK/ACK after successful detection, validates checksums and lengths with a bounded 512-byte receiver, and observes the first control message without recording its payload. Reports certificate request separately, without implementing or bypassing MFi. Wait for RFCOMM close callback before tearing down service records; preserve outbound detect-only path. Fix beta.43 browser regression test without weakening CSP. Hardware synchronization still requires validation.

## 4.72.25-beta.43 — compact CarPlay pairing comparison

- Compact touch layout with collapsible diagnostics and full-viewport comparison dialog. Explicit Codes match/Reject buttons replace manual typing. The displayed code is submitted only on a user press and revalidated against live HA state and the firmware deadline. Distinguish Bluetooth pairing and transport detection from unavailable CarPlay receiver. No firmware or Apple session changes.

## 4.72.25-beta.42 — CarPlay pairing controls (experimental)

- Selected-panel CarPlay page exposes explicit discovery, matching-code approval, stop/reject and targeted forget through existing Home Assistant ESPHome entities. Fresh verified config-entry observations, same-origin JSON controls, exact six-digit input and firmware-side timeout remain mandatory. No automatic approval, Apple authentication or full receiver. Existing audio and HID protections remain in firmware.

## 4.72.25-beta.41 — CarPlay Bluetooth authentication stages

- Track initial successful GAP authentication separately from explicit SSP numeric approval. Bind later comparison to the same peer, handle repeated success callbacks, accept an existing bond only through the authenticated/encrypted RFCOMM listener, and never approve an unseen code. Add security capability and key-type metadata logs (no key bytes). Optional targeted forget of the last observed CarPlay peer during this boot, only after test cleanup, with remembered/active A2DP and HID protection. No automatic reconnect or MFi session yet.

## 4.72.25-beta.40 — SDP/EIR UUID wire order

- Use canonical UUID byte order for SDP records and outbound searches. With the optional CarPlay component enabled, normalize only the two known accessory UUIDs in HCI Write Extended Inquiry Response's 128-bit UUID AD fields. Store normalized settings for dongle recovery. Add bounded SDP/L2CAP metadata tracing and host regression tests; preserve other UUIDs and the SSP confirmation policy. Discovery window is 180 seconds. This is a targeted workaround for the ESP-IDF 6.1.1 byte-order mismatch; hardware verification remains required.

## 4.72.25-beta.39 — experimental SSP numeric comparison

- Dedicated DisplayYesNo pairing during the explicit incoming CarPlay experiment. Compare the phone's six digits with the HA sensor and submit the same digits via the optional template text action; no automatic confirmation in this window. One peer, 25-second comparison, restore ordinary IO capability on cleanup. Pause new ordinary profile reconnect attempts, without intentionally dropping existing links. Add GAP, RFCOMM and HCI 041c diagnostics; leave HCI watchdog behavior unchanged. No MFi authentication or Wi-Fi handover.

## 4.72.25-beta.38 — SDP registration fix

- Fix the NUL-inclusive service name length required by ESP-IDF's SDP record integrity check. Add regression assertions for both names and log RFCOMM/SDP request errors, callbacks and GAP/EIR request errors. No YAML changes, no change to authentication or security policy.

## 4.72.25-beta.37 — experimental incoming Bluetooth discovery

- Opt-in 60-second discoverability window, encrypted RFCOMM listener, two experimental Wireless iAP and CarPlay SDP records with UUID inclusion in EIR, and bounded teardown. No address entry is needed for the inbound test. Existing A2DP/HID profiles stay initialized; ordinary Pair is refused during the window. No MFi authentication or Wi-Fi handover is implemented. Radio compatibility and iOS filtering require hardware verification.
- Log SDP status and record count for outbound testing; distinguish failed search from no usable RFCOMM service.

## 4.72.25-beta.36 — experimental outbound iAP2 transport probe

- Optional `portall_carplay` ESPHome component reuses the panel's USB HCI stack for one explicitly selected Bluetooth peer: SDP search for phone-side iAP2, authenticated/encrypted RFCOMM, six-byte iAP2 detection and bounded disconnect. No background inquiry, CarPlay EIR advertisement, authentication emulation, Wi-Fi credentials or full receiver. Failed or late operations cannot be reused for another peer. Existing configurations remain unchanged unless the component is selected.
- Read-only selected-panel iAP2 test status in the add-on; no connection claim. Compile fixture enables A2DP and HID with the probe; host test checks peer parsing and fragmented detection responses.

## 4.72.25-beta.35 — firmware compilation and diagnostic isolation (experimental)

- Compile a standalone ESP32-P4 ESPHome configuration with the USB Bluetooth controller diagnostic, A2DP and HID. Browser regression verifies the selected panel's transport status without claiming CarPlay connection. The add-on treats the diagnostic module as optional when reading panel status.

## 4.72.25-beta.34 — selected panel USB HCI diagnostics (experimental)

- Optional `portall_bt` controller text sensor reports existing USB HCI/Bluedroid transport observations without transmitting Bluetooth packets or changing profiles. Distinguish disabled, unsupported, not ready and transport active.
- CarPlay diagnostic separates the server hardware from the selected ESPHome panel using the existing verified Home Assistant ESPHome config entry. Fail to unknown on stale or ambiguous reports. No Apple pairing, iAP2, MFi or CarPlay receiver implemented. No audio, HID, Wi-Fi or AirPlay changes.

## 4.72.25-beta.33 — restore update version ordering

- Restore the established numeric beta suffix for Home Assistant update detection. A user running beta.31 reported the update entity displayed the newer beta.32-carplay.2 but marked it up to date and disabled the update button.
- Retain all CarPlay.2 interface and hardware diagnostic changes. No change to receiver capabilities, saved options or browser profiles. The real wireless CarPlay receiver is still not implemented.

## 4.72.25-beta.32-carplay.2 — hardware feasibility report

- Read-only, cached hardware observations on the selected CarPlay page. Check Wi-Fi AP capabilities using iw, visible Bluetooth controllers, system bus socket and apparent I²C node access. Never claim authentication, connectivity, or receiver readiness from these observations.
- No radio reconfiguration, I²C transaction, privileged mode, receiver installation or real iPhone pairing. CI tests diagnostic parsing, cache, access isolation and dashboard display.

## 4.72.25-beta.32-carplay.1 — CarPlay UI laboratory (experimental branch only)

- Optional CarPlay app with original icon in Prism Applications, movable to Home through the existing composition editor; target screen isolation.
- New top-level CarPlay provisioning and receiver settings toggle. The toggle controls only the UI during this process lifetime. No Apple receiver, pairing, wireless advertising or authentication is implemented.
- Explicit unavailable/disabled page. Browser and configuration regression tests; stable main remains beta.31.

## 4.72.25-beta.31 — automatic YouTube TV handoff

- Auto-transfer a recognized active HLS video once the first frame is ready and the Portall sender binding is available. Use the existing configured TV root plus the experimental `#/watch?v=` route; preserve the normal browser profile, user agent and per-link settings.
- No automatic stop when the video ID is absent, the configured link is ambiguous, or the sender binding is unavailable. Keep manual confirmed handoff and HLS fallback. Native AirPlay is stopped during a successful transfer to avoid competing audio; it must be enabled again afterwards.
- Test automatic and missing-ID routes and failed-transfer retry suppression in Chromium. Real iPhone metadata and actual YouTube TV playback remain unverified.

## 4.72.25-beta.30 — experimental YouTube TV handoff

- Discover the existing unambiguous HTTPS YouTube TV root automatically; preserve the browser profile and normal per-link settings. Offer the exact TV deep link when the authenticated YouTube sender supplies an explicit valid video ID. Otherwise keep HLS playing, with an optional confirmed switch to the TV app for standard phone pairing.
- Never derive a video ID from a playlist UUID or signed media URL. Native mirror/audio/HLS and PIN checks are unchanged unless the user confirms a transfer. Stop AirPlay before starting YouTube TV to prevent two audio sources; re-enable AirPlay in Receiver settings afterwards.
- Add native worker lifecycle and configured-link tests. iPhone metadata and TV deep-link playback still require physical validation; no automatic transfer until that is proven.

## 4.72.25-beta.29 — HLS startup locale fallback

- Set an explicit nonempty LANGUAGE preference for the native child, and add an upstream-source fallback when no locale is available. The beta.28 CI compiled both binaries and checked GStreamer plugins, but UxPlay aborted at startup; its upstream HLS language assertion is the suspected cause. Keep all authentication and HLS tests enabled.

## 4.72.25-beta.28 — experimental direct YouTube AirPlay HLS

- Enable HLS playbin3, route audio to the selected PulseAudio sink, relay direct video using the existing fullscreen JPEG viewer. Detect HLS start/stop separately; never expose stream URLs in logs.
- Require PIN-authenticated HTTP control (or same-peer handoff from a still-open authenticated mirror), scope permission to peer + session ID, restrict playlist serving to loopback GET and direct URLs to HTTPS YouTube/Googlevideo. Authentication is legacy Digest on trusted LAN; authenticated playlists are still trusted content, not a sandbox.
- CI checks plugins, native HLS auth/reconnect and rejection, plus existing mirror/PIN tests. Real YouTube playback on iPhone still requires hardware validation.

## 4.72.25-beta.27 — keep authenticated AirPlay viewer alive

- Retain the authenticated negotiation phase for up to 25 seconds; distinguish audio-only from mirroring, log capture readiness and navigation. Do not interpret video transition packets as a disconnected session. Read available FFmpeg JPEG bytes without waiting for a full 64 KiB buffer.
- Dashboard fallback now displays the actual local JPEG relay fullscreen, not only the PIN. Keep dedicated viewer navigation for other pages. Browser test covers auth-to-media gap and dashboard frame without manually opening the viewer.
- Keep direct YouTube HLS disabled until authenticated HLS path is validated; mirror mode and direct app streaming are distinct.

## 4.72.25-beta.26 — avoid legacy PIN/Digest mismatch during SETUP

- Use upstream random-password mode `-pw` (no fixed password) instead of `-pin`. In pinned UxPlay 1.74, the legacy PIN callback returns NULL and length -2, but the SETUP Digest path treats any nonzero length as a password; a client sending Authorization can reach strlen(NULL). This is a plausible cause of the observed SIGSEGV, not a confirmed native backtrace. Keep authentication mandatory and show a newly generated four-digit code for each connection. Digest MD5 is weaker than Apple legacy pairing; use only on a trusted LAN.
- Native CI now exercises actual SETUP challenge, wrong password rejection, valid password acceptance, invalid media-key validation and survival. Does not emulate real iPhone video.

## 4.72.25-beta.25 — native crash isolation

- Use upstream `-d 1` to suppress verbose packet data while retaining protocol diagnostics. Record only allowlisted request stages and the last stage on a native child crash. The physical-device SIGSEGV remains unlocalized; this is a mitigation and diagnostic change, not a confirmed upstream crash fix.
- Extend native CI to request binary-plist TXT and normal GET/info before PIN, and observe 25 seconds of runtime in the distributed add-on image.

## 4.72.25-beta.24 — live native AirPlay switch state

- Distinguish starting, registered/ready, connected, stopping, failed and off in Connections. Keep native controls on the same page and poll actual add-on state every second. Log explicit dashboard ON/OFF requests without secrets. Test asynchronous transition and receiver failure in the browser fixture.

## 4.72.25-beta.23 — native runtime stability and diagnostics

- Limit FFmpeg capture to one encoder/filter thread; retry only isolated capture exits (at most twice), retaining active receiver and pending PIN. Name the failing child, exit status and allowlisted error category without logging sensitive UxPlay output.
- Validate actual published Portall image with shared PulseAudio sink and native RTSP PIN request on both architectures. Verify native adapter and worker source hashes.

## 4.72.25-beta.22 — native PIN lifetime and dashboard fallback

- Preserve a pending PIN across the initial RTSP connection closing; clear after pairing, replacement, expiry or receiver stop.
- Show a local four-digit PIN dialog directly on the selected dashboard/saver, independent of automatic sender navigation.
- Add a real RTSP pair-pin-start request against the compiled upstream receiver in both CI architectures, including socket-close survival. No PIN values enter logs.

## 4.72.25-beta.21 — native PIN display fix

- Canonicalize the selected launcher URL with panel status query before starting the AirPlay watcher; the previous guard rejected real panel-qualified URLs.
- Read the pinned UxPlay 1.74 dedicated PIN event directly, preserve leading zeros, show large digits locally and never print PINs to the journal. Tests exercise actual polling from a panel-qualified URL.

## 4.72.25-beta.20 — native AirPlay integration candidate

- Opt-in native UxPlay 1.74 separate process, internal mDNS, local native PIN/media viewer and selected panel PulseAudio sink. Automatic sender navigation with manual navigation precedence; no app tile. Experimental, not tested with physical iOS yet.
- Corresponding upstream source and build instructions travel with the binary. No upstream code is linked into Portall.

## 4.72.25-beta.19 — automatic AirPlay lab pairing prompt

- Remove the manual AirPlay application tile; keep the receiver switch in Connections. A valid HAP lab Pair Setup request opens a local PIN prompt on the launcher; successful enrollment, expiry or cancellation hides it automatically.
- Rate-limit automatic PIN windows; discovery probes do not open them and SRP authentication is still mandatory. Native iOS discovery, mirroring and audio remain unimplemented.
- Exercise the automatic prompt using a real TCP HAP fixture and browser.

## 4.72.25-beta.18 — AirPlay dashboard shutdown

- Close the diagnostic listener immediately and withdraw Bonjour independently; a slow or failed multicast goodbye no longer blocks the dashboard OFF request. Prevent restart until old announcement cleanup finishes.
- Refresh the actual switch after a failed request and explain that native iOS screen mirroring may hide this diagnostic receiver. No manual IP needed; no native video/audio advertised.
- Add delayed/failing Bonjour and HTTP regression coverage.

## 4.72.25-beta.17 — automatic AirPlay LAN detection

- No manual Home Assistant or iPhone IP required. Detect the private interface and real subnet on the route to the selected panel; advertise Bonjour only on that interface. Reject off-subnet peers. Legacy bind and peer fields are optional diagnostic overrides; blank or absent values use automatic mode.
- Pairing still requires the local time-limited PIN and cryptographic identity verification. Discovery and diagnostic handshake only, no iOS mirroring or audio yet. AirPlay still starts OFF after restart.
- Log routing and bind failures rather than silently requiring IP configuration. Windows client and firmware unchanged.

## 4.72.25-beta.16 — optional AirPlay discovery and pairing laboratory

- Dashboard Settings > Connections: independent Windows receiver switch and opt-in AirPlay diagnostic switch. AirPlay requires explicit panel, HA LAN IPv4 and test phone IPv4. Off by default and after restart; off closes the diagnostic TCP listener and withdraws Bonjour. One allowed peer, local pairing window and private Ed25519 identity storage.
- AirPlay Lab application shows pairing diagnostic page, with HAP-style eight-digit setup code and authorized device count. Actual iOS discovery and pairing compatibility remain unverified. No video or audio reception from Apple devices, no advertised playback features, no DRM handling.
- Windows software, firmware and audio transport unchanged relative to beta.11.

## 4.72.25-beta.11 — audio continuity and Prism widgets preview

- Keep the selected page alive with a 500 ms presence heartbeat independent of JPEG decoding, with a five-second expiry. A heartbeat cannot reactivate a closed viewer; explicit exit still revokes audio and video. Log explicit closure versus expiry.
- Increase streaming PCM read tolerance to 2 s, bounded playback writes to 250 ms, and PulseAudio latency target to 120 ms. Reconnect up to four times after a streaming write interruption while the same Windows audio process remains active, with existing pinned TLS authentication; explicit standby still stops audio. Decode audio worker diagnostics as UTF-8. These changes do not measure actual device underruns or guarantee recovery from all failures.
- Windows Widgets gains Prism visual styles and a less crowded initial dashboard; existing saved widget positions, pages, sources and explicit settings remain. No firmware or GPU backend change.

## 4.72.25-beta.10 — vendor-neutral GPU capture preview

- Optional Windows Graphics Capture / D3D11 native backend, with automatic hardware adapter selection for NVIDIA, AMD and Intel and GDI fallback. The installer embeds and signs the new PortallCapture.dll. No CUDA runtime or vendor SDK needed.
- Three GUI capture settings: Auto, CPU (GDI), GPU (WGC/D3D11). Auto and GPU both safely fall back to GDI. Applies to latest-JPEG PD09/PD10 only; legacy PD07/PD08 remain unchanged. Actual selected adapter is logged, not inferred from installed GPUs.
- Native capture targets only the independently verified non-primary PTL0001 monitor, preserves Windows capture indicators, and stops in standby. Unchanged GPU frames skip JPEG encoding apart from a 500 ms keepalive. Existing monitor checks before/after capture and send remain.
- GPU staging readback and BGR24 conversion remain CPU-side; JPEG is still the existing software encoder. nvJPEG, NVENC, direct P4 relay and TCP raw test are deferred. No wire protocol, audio, widgets or firmware change. GPU/virtual monitor support and performance require physical tests.

## 4.72.25-beta.9 — PD10 independent cursor (experimental)

- Separate Windows cursor hotspot and common shape ID from JPEG capture. A dedicated pinned TLS PC10 connection (LAN port 7254) uses a short-lived capability issued only to the authenticated PD10 video session. Up to 120 Hz sampling target, changed coordinates plus periodic keepalive; no input injection or physical-screen coordinates. Standard shapes are vector approximations; custom cursors use a generic arrow.
- One latest cursor state in the add-on; a loopback, viewer-scoped event stream updates an overlay in Chromium without waiting for the next Windows JPEG. Standby, disconnect, stale state and viewer changes hide the overlay. If the cursor connection fails, the Windows client resumes JPEG cursor composition; a short transition may show both.
- Checkbox Curseur independant (PD10) allows direct comparison with PD09. Audio, firmware, widgets and video window settings unchanged. The final Chromium capture and ESP32-P4 display rate still limit visible cursor motion. No direct P4 composition or raw TCP benchmark yet.

## 4.72.25-beta.8 — PD09 latest-frame transport and TLS link test

- Separate capture/encode, TLS writer and ordered ACK reader. A one-slot latest-JPEG mailbox replaces unsent frames instead of accumulating them. Keep monitor identity checks, standby generation invalidation, view controls and existing audio. Reuse the encoder MemoryStream; JPEG payload arrays remain immutable per frame.
- Select 2–4 credits and 64–512 KiB TCP send buffer (defaults 2 and 256 KiB) in Windows; optional quality feedback, off by default. Uncheck Dernier JPEG (PD09) for PD08 comparison, uncheck ACK asynchrone for PD07. Negative A/V offset still uses PD07.
- Paired-only PT09R TLS upload speedtest: disconnect video first, click Debit PC -> HA; fixed 8 MiB, 30-second receiver deadline, no JPEG publication and no new listening port. Measures this link rather than HA -> ESP32-P4.
- Report ACK RTT, credit wait, JPEG age, replacements, stale/rejected frames, and quality. Actual frame presentation and glass-to-glass latency remain hardware measurements.
- Update Windows and add-on together. No firmware, audio transport, or widget changes. No DXGI or direct JPEG path yet.

## 4.72.25-beta.7 — PD08 bounded asynchronous ACK transport

- Windows can send two JPEG frames before waiting for a credit, with an independent TLS reply reader. Capture starts after credit becomes available, keeping no growing queue of old JPEGs. Ordered acknowledgments and touch input remain intact; control messages drain the window before transmission. Standby and monitor identity checks are preserved.
- Select ACK asynchrone (PD08) in the Windows client (default). Uncheck for PD07 A/B comparison; negative A/V offset automatically uses the legacy path for video delay. Existing audio and panel firmware are unchanged.
- Windows logs ACK-confirmed FPS, payload rate, capture/encode/send/ACK RTT, credit wait and window occupancy. ACK is receiver acceptance, not panel presentation. No standalone link speedtest in this release.
- Update add-on and Windows client together. Hardware performance remains to be measured.

## 4.72.25-beta.6 — Secondary display latency experiment (PD07)

- Target up to 60 FPS; existing configuration values and 15 FPS default are retained. PD02–PD06 clients receive at most 30 FPS, PD07 negotiates the higher target with the same authenticated framing, touch and desktop/widgets controls.
- Avoid full-size GDI+ resize when source already matches target. At 30+ FPS overlap capture/encode with the current TLS send/ACK using at most one prefetched JPEG. Discard stale images, stop on standby, preserve monitor checks and synchronous video-delay path; optional Pipeline video checkbox enables comparison.
- TCP_NODELAY on server; pace browser polling from request start instead of adding 34 ms after decode; no parallel fetch or new unbounded queue.
- Report capture, encode, send, ACK/input, image age and stale counts on Windows, receive/validate/ACK timings on add-on. These are stage timings, not panel FPS or glass-to-glass latency.
- Preserve audio transport, firmware, pairing, widgets and existing driver. No direct JPEG bypass of Chromium or DXGI capture yet.
- Update add-on and Windows client together. Hardware A/B and actual FPS improvement remain to be verified.

## 4.72.25-beta.5 — Accueil and Bureau / Widgets at the top of the secondary display

- Touching the secondary display brings up, at the top as **Accueil** always did, **Accueil** and beside it **Bureau** (the plain Windows desktop, to work on it) or **Widgets** (the widgets back). The label follows what the PC really shows. They go away again after four seconds; the touch that brought them up still reaches the PC.
- The Windows client tells the add-on what it shows (PD06). With an older add-on it falls back to PD05 (touches, no Bureau button), then PD04.
- Update the add-on and the Windows client (PortallSetup) together.

## 4.72.25-beta.4 — The screen's touch drives Portall Widgets

- With the matching Windows client, the panel's touches reach Portall Widgets on the PC, like an Android home screen: a tap presses the button under it, a drag that starts on a slider moves it, and a sideways swipe turns the page. A swipe to the right on the first page shows the Windows desktop; a swipe to the left there brings the widgets back.
- The touches travel on the picture's own TLS connection (PD05). An older Windows client is answered exactly as before (PD04), and a tap then still shows **Accueil**.
- The widget editor's **Image…** offers what was downloaded on the screens (the Files tile) and a picture's link, beside a file of the PC. The paired PC asks the add-on for them on TCP 7253 with the same pairing; only pictures the Files tile lists are given.
- Update the add-on and the Windows client (PortallSetup) together.

## 4.72.25-beta.3 — The PC page is removed

- The **Mon PC** tile and its page are gone, and the add-on no longer listens on TCP 7253. Portall Widgets in the Windows client replaces it: a board of widgets laid out on the PC and shown on the Portall screen.
- Update the Windows client (PortallSetup) with this version: it no longer tries to reach the PC page.

## 4.72.25-beta.2 — The PC page (experimental)

- A **Mon PC** tile beside **Écran secondaire** opens a page of the paired PC, drawn by the add-on so the panel's touch works on it: what plays (picture, title, application, previous / play-pause / next), a volume slider per application and for the whole PC (tap to set, drag to move, tap the icon to mute), and the PC's processor, graphics, memory, disk and network load with the two busiest programs. Tabs lead to Home and to the Windows desktop.
- The Windows client sends it over its own TLS connection on port **7253**, with the existing pairing key, while the secondary display is connected (shown or not). Commands are a fixed list checked on both sides. Processor temperature is not shown: Windows does not give it out without a third-party tool.
- The application list for **Son d’une application** starts with the programs Windows says play sound (Wallpaper Engine plays from `wallpaper64`, not from its settings window).
- Update the Windows client (PortallSetup) with this version.

## 4.72.25-beta.1 — Windows application audio (experimental)

- Stream the selected application and its children to the active secondary display. Use the existing pairing and panel speaker/Bluetooth routing. Sharing stops on standby or disconnect. The two-second test remains available.

## 4.72.24 — Portall Audio first hardware test

- Optional PA01 TLS audio listener on TCP 7252, authenticated with the existing paired PC credential and gated by an active PD04 video session and selected viewer. Audio failures do not interrupt video.
- Route bounded 20 ms stereo S16LE/44.1 kHz blocks into the selected panel's existing PulseAudio sink; preserve the normal sender, mixer, volume and internal/Bluetooth routing. No ESP32 firmware changes.
- Windows GUI adds Tester le son, a quiet two-second test tone. This validates transport only; independent Windows audio endpoint, application sound capture and A/V synchronization are not implemented yet.

## 4.72.23 — Remove obsolete Windows discovery option

- Remove the old MS-MICE discovery-only switch from defaults, schema, French/English configuration labels and add-on startup. No mDNS diagnostic announcement or TCP 7250 listener is started.
- Migrate saved settings to discard the retired option while preserving the selected screen, Portall Display settings and existing pairing. Correct outdated mirroring-only descriptions and document the graphical client.
- PD04 Windows client, virtual driver and ESP32 firmware are unchanged.

## 4.72.22 — Portall Display standby and identity

- Add PD04 viewer demand control: suspend capture and JPEG transmission when the selected secondary-display page is left or hidden; resume on return. A two-second viewer lease also handles lost page-close notifications. Keep the authenticated control link and virtual Windows monitor alive.
- Add a dedicated dual-display icon for the dashboard tile, Windows application, setup and shortcut. Minimize to the Windows notification area, with restore/connect/disconnect/quit controls.
- Preserve PD02/PD03 compatibility (older clients do not pause). Update both Windows and add-on to use PD04. No ESP32 firmware changes.

## 4.72.21 — Portall native panel geometry

- PD03 extended-desktop clients receive authenticated panel width and height, accounting for rotation. Existing PD02 clients remain supported; update the new Windows extended client together with the add-on.
- Ask Windows for the matching native mode on PTL0001 only; preserve proportions if that mode is unavailable. The current driver advertises 1280×800, 800×1280 and 1024×600; other modes are not guaranteed.
- Remove browser navigation strip on the selected local secondary-display page and hide its Home link during video (tap the image to reveal it). No firmware change.

## 4.72.20 — Portall independent Windows display integration

- Add a dedicated Windows 11 x64 IddCx virtual monitor source, software-device lifetime helper, and separate WDK CI artifact (unsigned development build). Native landscape/portrait modes, one monitor, unique Portall identity.
- Client `-Extend` starts the helper and waits for an independent Portall monitor; refuses fallback to a physical or primary display. Existing mirror mode and PD02 TLS pairing unchanged.
- Driver signing and real Windows runtime/capture validation are outstanding. Monitor 60 Hz mode is distinct from JPEG streaming FPS. No firmware changes.

## 4.72.19 — Portall Display pairing and connection settings

- Replace the long code with a six-digit comparison and explicit approval on the selected panel. TLS certificate-bound nonce commitment, persistent certificate and random PC credential; Windows stores it using DPAPI. One paired PC per panel, replaced only on approval.
- Configure default FPS, maximum image width and JPEG quality in the add-on; client arguments can override defaults. Display measured JPEG FPS and bandwidth on the PC every five seconds.
- Update the Windows client together with the add-on; v1 clients are incompatible. Still mirrors an existing monitor, not an extended desktop.

## 4.72.18 — Portall Display v1

- Add an optional private-LAN TLS receiver on TCP 7251 and a Windows PowerShell client for mirroring an existing display. The on-screen pairing code pins the certificate and authenticates the client; no manual token in Supervisor settings.
- Reuse the selected panel’s existing JPEG bridge; no firmware changes. No Win+K, virtual monitor driver, audio or touch forwarding yet.
- Add TLS/JPEG regression and Windows client compilation/encoding checks.

## 4.72.17 — Windows discovery network diagnostic

- Add an explicit opt-in MS-MICE diagnostic: advertise `_display._tcp.local`, listen on TCP 7250 on the private IPv4 interface used by the selected panel, and log bounded MS-MICE messages without initiating RTSP or receiving media.
- Log whether a Linux Wi-Fi radio is visible; no radio settings, privileges or ESP32 firmware changes. Native Win+K discovery still requires a Wi-Fi Direct announcement and is not validated.
- The diagnostic is off by default and cannot expose the private JPEG bridge. Add wire-format, TCP framing and DNS-SD metadata checks.

## 4.72.16 — Secondary display on shared homes

- Automatically isolate the selected active Portall screen when it shares the house launcher, keeping shared links and copying existing visual state on the first split. No manually configured individual launcher.
- Preserve the original shared assistant-home selection; no second screen is woken by the automatic split.
- Explain the screen name using My screens, and log missing, disabled, kiosk or direct-URL selections instead of silently hiding the tile.
- Test actual launcher routing and Prism Applications with two screens, including the other screen's missing receiver route. Miracast and AirPlay are still not implemented.

## 4.72.15 — Visible secondary-display settings

- Put Secondary display in a separate configuration section directly after My screens, with an enable switch, associated screen and display name.
- Migrate saved options automatically, preserve the selected screen and enabled state, remove the old manual token and leave other settings intact.
- Generate an internal per-process receiver key; store it only in a private temporary file for trusted local test producers. No token in the form, page or logs.
- Keep the bridge opt-in and dedicated to a single launcher. The name is not advertised yet; Miracast, AirPlay and extended desktop negotiation remain unimplemented.

## 4.72.14 — Experimental secondary-display bridge

- Add an optional, dedicated-panel Secondary display tile. In Prism it is available in Applications and can be placed on Home as usual.
- Provide a loopback-only, authenticated JPEG ingestion endpoint and a bounded latest-frame viewer. No new firmware, listener, codec package or Windows driver.
- This is a receiver integration milestone, not a Miracast implementation. Windows discovery, extended desktop negotiation, audio and input forwarding are not implemented.
- Disabled by default; refuses shared launchers. No changes to the ordinary launcher, assistant, or weather when disabled.

## 4.72.13 — Voice assistant on the real Portall home

- Remove the separate assistant canvas, overlay compositing and extra browser page. Start an Assist conversation by opening the configured Portall home, using the original movable avatar with its existing voice expressions.
- Close the screen saver when Assist starts. The saver avatar, if enabled, remains decorative and no longer follows the voice session. Stay on Home when the session ends; manual input, explicit voice navigation and camera alerts take priority.
- Replace the assistant overlay setting with optional `assistant_home` selection for shared launchers. Preserve the existing fog SVG, firmware protocol and saved appearance.
- Regression checks the real launcher, conversation lifecycle, panel routing and fog. Physical display validation remains pending.

## 4.72.12 — Compact floating assistant and fog icon

- Replace the full-screen assistant scene with the original small animated face composited over the current picture, including video and the screen saver. Keep the underlying capture, navigation and audio running; reuse the existing avatar on the launcher or saver when visible.
- Draw fog with a local SVG rather than a missing emoji glyph, on the launcher and screen saver. The icon follows the chosen weather text colour and updates without a reload.
- Limit the transparent avatar capture to eight small images per second during a voice session. No additional capture when idle. Camera alerts retain priority and manual input dismisses the overlay without blocking ordinary page input.
- Browser regression exercises the real face, alpha compositing, weather changes and preserving the original page. Physical panel validation remains pending.

## 4.72.10 — Assistant over video and applications

- Give the original animated avatar a temporary full-screen scene during listening, processing and responding, including over video, web pages and the screen saver. Return to the same browser page 1.2 seconds after idle; never navigate away or restart playback.
- Reuse the launcher’s existing Home Assistant satellite follower through a bounded local long-poll; no new Home Assistant websocket or firmware protocol. The ESPHome YAML still owns physical wake-up and audio ducking.
- Manual touch/key and explicit voice navigation take precedence; camera alerts take priority. Kiosk mode is unchanged. For multiple panels sharing a launcher, opt in exactly one with `advanced.assistant_overlay: true`, or configure individual launchers with their own satellite.
- Browser and state-transition regression covers the real avatar and preserving the original page. Hardware validation remains pending.

## 4.72.8 — Fix Security camera access under Supervisor

- Use the authenticated Supervisor REST API for finite camera state requests, then connect to the Home Assistant origin directly with the rotating camera-specific access token (server-side only). The Supervisor generic REST proxy buffers MJPEG and cannot carry the continuous stream reliably.
- If direct MJPEG is unavailable, fall back to a live preview from finite camera snapshots at roughly one image per second. Log sanitized camera-specific diagnostic outcomes without credentials. Preserve camera allowlist, loopback isolation and the existing alert path.
- Browser regression simulates the Supervisor's non-streaming proxy, direct MJPEG token access and a camera requiring the snapshot fallback.

## 4.72.7 — Floating Prism avatar and Security cameras

- Restore the original freely movable avatar, including eye, mouth, expressions and position persistence. Remove Assistant from Prism navigation and Studio; retain every other saved tile. No automatic voice-driven page change.
- Optional `security_cameras` list adds a Security tab for configured cameras. Select one live feed at a time; stop the stream when leaving Security. Reuse Home Assistant's camera proxy stream, with server-side credentials, a loopback-only allowlisted endpoint and bounded concurrent requests. No credentials in the page.
- Cover saved positions, expressions, one/multiple cameras, allowed entity IDs, stream cancellation and actual voice states with simulated Home Assistant. Classic/Dashboard remain unchanged.

## 4.72.6 — Voice-triggered Prism assistant

- Automatically open the holographic Assistant from Prism's Home or Applications when the configured voice satellite starts a session. Keep it visible through listening, processing and responding, then return to Home 1.2 seconds after idle. Cancel the return if a new request starts. Manual navigation wins; opening Assistant manually keeps it open. Studio and the appearance dialog are not interrupted. Existing voice link commands retain their navigation path.
- Reuse the existing voice long-poll connection and avatar states, with no additional polling or firmware changes. The behavior applies while the Prism launcher is displayed, not over external web/media pages or the screensaver.
- Browser regression drives the real local voice endpoint through a simulated satellite, including repeated sessions, manual navigation, editing and application links.

## 4.72.5 — Prism holographic assistant and clean views

- Remove decorative headings, subtitles and empty-page text across all Prism views. Retain all app names, navigation labels, assistant status and functional Studio instructions.
- Give the dedicated Assistant view a full-size luminous sphere, static blue/violet backdrop, optical rim and projection ring around the original animated SVG. React to existing real voice states (listening, thinking, speaking) using state-based halo colors. No added idle animation loop. Home wallpaper, tile size and saved composition are unchanged; the dedicated scene temporarily uses its own backdrop and hides the header.
- Map the original voice engine's surprised/thinking/happy states to the listening/thinking/speaking halo and status. Browser tests check the actual moving mouth, eye shapes, expression overlays, weather reactions, responsive orb and restoration of Home. Restore keyboard focus to the actual Settings opener when closing the appearance dialog. Physical panel performance remains to be validated.

## 4.72.4 — A clean Prism home

- Remove the Home heading and introductory subtitle from the visible Home canvas, including their reserved space. Keep the contextual heading in Applications, Assistant and Studio. Clock, date, weather and user-selected favorites remain unchanged.

## 4.72.3 — Clean Prism navigation

- Remove duplicate Settings and Studio buttons from the header and main content. Both actions now live exclusively in Prism's navigation rail (bottom dock in portrait/solid palettes). Keep the original appearance dialog, Studio persistence and Classic/Dashboard settings buttons unchanged.

## 4.72.2 — Stremio icon

- Embed the official full-color Stremio SVG in the local icon library. `icon: stremio` now displays the purple/blue service mark in all launcher layouts, without network requests or configuration changes.

## 4.72.1 — A completely user-defined Prism home

- New/reset Prism compositions have zero favorites, including the assistant and entity tiles. Newly configured links are not pinned automatically. Existing saved favorites stay intact; Studio's Empty home removes all favorites without resetting palette, sizes or colors.
- Add a direct Home Assistant navigation shortcut when a configured HA web link is present. It follows the real configured URL through the sender, preserving per-link behavior and never exposing credentials. Assistant remains independently accessible.

## 4.72.0 — Three launcher layouts

- Retire Aurora and Nexus and their private CSS, markup, quick-control code and browser tests. Classic, Dashboard and Prism (all seven finishes) remain.
- Migrate old shared/per-screen layout values to Prism, including old local appearance files. Preserve existing other settings and accept the retired schema values for upgrades. No retired layouts in the appearance editor.
- Keep diagnostics, Speedtest, real entity controls, assistant and streaming behavior unchanged. Separate diagnostics tests from retired layout checks.

## 4.71.2 — Prism navigation and floating widgets

- Separate Home (selected favorites), Applications (all configured links and entity controls), and Assistant views; the active navigation item follows the actual view. Studio can freely add/remove any tile from Home, resize/reorder and change its color or border.
- Center application icons and labels, restore the original avatar as a properly sized in-flow card, ignore obsolete detached Prism avatar positions, and keep the clock/date/weather floating without a frame, fill, blur or shadow. Other layouts unchanged.
- Migrate previous Studio compositions while preserving their order, sizes and colors. Add browser checks for actual avatar geometry and visible SVG pixels, view navigation, favorites persistence, border removal and floating widgets.

## 4.71.1 — Prism Crystal (experimental)

- Four additional translucent Prism finishes: Obsidian, Opal, Spectrum and Amber. Static chromatic rims, optical edge highlights, restrained backdrop blur and a layered ambient background when no wallpaper is set.
- Floating navigation rail on landscape screens, bottom dock on portrait/narrow screens. Real home, applications, assistant, Studio and appearance actions; no duplicate Quick Control.
- Retain all Prism tile formats, per-tile colors, composition persistence and the original three solid palettes. No live distortion animation or streaming/firmware changes.
- Browser tests cover all seven palettes, responsive rail, save/cancel and a real wallpaper fixture. Physical-panel performance still needs validation.

## 4.71.0 — Prism Studio (experimental)

- Optional fifth launcher with a colorful, responsive bento grid. Three static palettes (Midnight, Dusk, Daylight), individual tile colors, four tile sizes and touch-friendly swap/move controls. Auto palette follows the existing light/dark setting.
- Studio previews edits in the real page; Save persists a validated composition atomically in the add-on data directory. Cancel restores the original composition; new configured links appear automatically. Individual launchers keep their own composition; shared launchers share it.
- The original animated avatar is a movable card, with live voice state when configured. Real configured links and Home Assistant entity actions are reused; no fake controls or media previews. Existing appearance settings and Nexus-only Quick Control remain available.
- No changes to the sender, protocol or ESPHome firmware. Browser and physical-panel validation are required.

## 4.70.2 — Nexus-only quick controls

- Keep Quick Control exclusively in Nexus, in its bottom navigation and top-edge gesture. Classic, Dashboard and Aurora retain their original appearance settings button, with no quick-control button, dialog or gesture listener.
- No changes to the streaming engine, firmware, or other launcher layouts.

## 4.70.1 — Nexus layout refinement (experimental)

- Give Nexus its own continuous applications grid, a separate smart-home column, and a real bottom assistant card with live voice state. Keep the wallpaper visible without a dark header strip.
- Size the content rather than zooming the entire grid; keep touch targets readable even with tiny tiles. Add functional bottom navigation for home, applications, quick controls, optional network test and appearance.
- Preserve the original avatar, movement, voice links, themes, wallpaper and other layouts. No invented entities or camera previews.

## 4.70.0 — Nexus (experimental)

- Optional fourth launcher layout, with real configured applications and entity tiles, the existing animated assistant, wallpaper and appearance preferences. Classic, Dashboard and Aurora remain selectable.
- Launcher quick panel: appearance, network test (when configured), and shortcuts to existing actionable Home Assistant tiles. No new device permissions or Wi-Fi switching.
- Read-only Portall Diagnostics in the authenticated add-on web UI: per-panel sender lifecycle, recent numeric streaming statistics and bounded in-memory history. Enable `debug.stats` for samples. No raw logs, credentials or URLs are retained.
- No changes to the streaming engine, wire protocol or ESPHome firmware. Experimental; physical panel validation is required.

## 4.69.1 — A picture that froze while the video went on

- **Fixed: the screen could stop changing while a video went on playing behind it, with its sound**, until the add-on was restarted. A touch brought the pictures back for two seconds, then it froze again. It showed most after the screen had been asleep and woke, but any page could meet it.
- The cause was in Chrome's capture: when the capture is stopped and started again while pictures are flowing, about one time in eight Chrome hands the new capture one picture too many. The add-on took that as the browser's limit and kept it for good, so from the next start it waited for a picture Chrome would never send. Measured on Chrome 153: 10 of 80 restarts.
- The limit is now learnt again at every start. And if the browser ever sends nothing for a second while pictures are waiting, one is given back anyway, so the picture can no longer stay stuck. With `stats` on, a line ends in `1 unstuck` when that happened.
- No change to the board, the picture format or the sound.

## 4.69.0 — Lighter pictures for the same image

- **Every picture is compressed with tables made for it** instead of the standard JPEG ones: the same pixels, 8 to 11% fewer bytes for a video frame at quality 25-30, 12 to 15% for a whole dashboard, up to 42% for a small change. Still baseline JPEG, which the ESP32-P4's decoder reads its tables from either way; nothing to change on the screen.
- **Where `max_rate` holds a video back, the saving goes into the quality**: on a video-like page held to 1500 KiB/s, quality 28 became 34 at the same 30 pictures a second.
- It costs about 2 ms of the add-on's computer per whole picture. On a machine already at its limit that is a few pictures a second fewer: turn **`jpeg_optimize`** off in a screen's *Advanced* to go back to the standard tables.
- No change to the board, the picture format or the sound.

## 4.68.0 — YouTube TV in HD and at film pace by default

(4.67.0 is the number the experimental-portall-video-smooth branch already published as an image, so this release skips it.)

- **YouTube TV is always drawn at 1920x1080 or more** and reduced to the screen, where it was the `youtube_tv_hd` setting. On a panel, the same 60 fps video showed 52 new pictures a second with it and 30 without: YouTube gives a 1280x800 player a 30 fps version. Other pages keep the screen's own size.
- **On YouTube TV's watch page with a link at `fps: 50` or more, the fast capture is always on**: the browser is let two frames ahead instead of one, and the loop looks every 4 ms instead of 8. The `video_fast_capture` setting is gone. The log says `Capture: film pace, two frames ahead, for ...` when it starts and `Capture: ordinary pace` when it stops.
- A leftover `youtube_tv_hd` or `video_fast_capture` line in Advanced is warned about once and ignored.
- **`stats` always says the quality the pictures went out at**, not only when `max_rate` lowered it: a link sent at its own quality (Jellyfin, reported) used to show no quality at all.
- No change to the board, the picture format or the sound.

## 4.66.0 — Experimental video capture profile

- Opt-in per-panel `advanced.video_fast_capture: true`: on YouTube TV watch routes at 50+ requested FPS, pump CDP at 4 ms instead of 8 ms and release up to two observed screencast slots instead of one.
- Off by default; dashboard, Aurora, wallpaper, avatar, appearance, touch priority, saver and alert paths retain normal pacing. No JPEG quality, pixel composition, protocol, audio or ESPHome firmware changes.
- Synthetic browser benchmark and regression workflow; real 55 FPS and network/audio stability are not yet established. Disable the option to return to ordinary capture.

## 4.65.0 — Experimental local network test

- Optional authenticated TCP test between the add-on and the panel, accessible from launcher settings; reports download, upload and TCP request RTT. No internet service or C6 firmware change.
- Requires the optional ESPHome `portall_speedtest` component and a matching per-panel key. Bounded tests, no background tests; display stream stays connected.

## 4.64.0 — Experimental per-display kiosk mode

- Optional dashboard navigation guard, scoped to a single Portall display; HA settings on other devices are unchanged.
- Dedicated non-admin account token, no reuse of the ordinary browser profile or shared link tokens.
- Optional PIN unlock via a five-second upper-left corner hold, automatic relock after five minutes, sleep or disconnect.
- Kiosk is a navigation/UI guard, not a replacement for Home Assistant permissions. External iframe cards and custom frontend cards need testing. Off by default.
- Corrected audio port translations and documentation link.

# Changelog

## 4.63.0 (experimental)

- Opt-in separate PCM TCP connection per panel: set `portall.audio_port: 5001`
  in ESPHome and `advanced.audio_port: 5001` for that panel in the add-on.
- Independent sender thread and bounded PCM receive path on the P4. The
  video connection stays unchanged and carries touches, keys and settings.
- Fall back to the existing shared stream if the audio handshake fails.
  Reconnect both after an active audio write failure. No C6 firmware change.
- Keep separate network timings for each socket. No quality or rate changes.
- Experimental: no new presentation timestamps or A/V sync algorithm yet.

## 4.62.5

- Restore the 4.62.3 TCP send path after a reported video fluidity regression:
  one blocking sendall per protocol message, no per-socket I/O timeout.
- Keep the existing 64 KiB TCP_NOTSENT_LOWAT and TCP_NODELAY settings from
  4.62.3, and retain the 4.62.4 TCP/audio diagnostics and shutdown handling.
- Restore the previous refined-frame rate accounting for a controlled
  comparison with 4.62.3. No changes to panel firmware or wire protocol.
- Update the sender regression test to require one complete message per write.

## 4.62.4

- Network experiment: bound individual TCP writes to 16 KiB, keep the existing
  64 KiB unsent threshold, and reconnect after a stalled socket write.
- Report local socket acceptance rate, longest write, audio queue depth,
  queue age and write gaps; on Linux include TCP RTT, retransmissions,
  unacknowledged segments, unsent bytes and advertised send window.
- Charge periodic refined-frame redraws to the existing video byte budget.
- Preserve the wire protocol, existing settings, and ESPHome firmware.
- Add dependency-free sender regression checks and a Guition-like simulated
  receiver option for the existing browser latency test.

## 4.62.3

- Aurora: remove the horizontal divider below the clock and date.
- Restore the existing Tiny, Small and Medium tile-size choices in Aurora,
  including in the on-screen appearance editor. All tile groups use the
  selected scale; column widths remain governed by the grid's column count.

## 4.62.2

- Aurora: remove the compulsory wallpaper tint. With background blur off,
  stop the unnecessary 6% zoom; with dim also zero, disable the filter entirely.
- Wallpaper blur and dim remain controlled by the existing appearance settings.
  Keep the other layouts, wallpaper motion and saver unchanged.

## 4.62.1

- Redesign Aurora with a neutral anthracite/light palette, larger original
  app logos, a clock and larger assistant, and a separate smart-home column.
- Configured Home Assistant entities use their existing live state and action
  handlers; configured scenes and scripts appear under the applications.
  No placeholder devices, invented readings or new Home Assistant services.
- Aurora uses its own readable scale, without changing the saved tile size
  for the other layouts; it supports up to five app columns.
- Keep both old layouts and existing wallpaper, theme and motion settings.

## 4.62.0

- Optional Aurora launcher layout: a compact top bar and gradient app cards.
  Select it from the existing appearance settings, and switch back to Classic
  or Dashboard at any time. Existing settings, links and entity controls stay.
- On a plain background, the existing motion switch enables an optional slow
  gradient animation for performance experiments; off keeps the background still.
- No panel firmware update is required. No changes to the sender or protocol.

## 4.61.1

- **Coming back to the launcher no longer shows it without its wallpaper
  first.** Back from a link, the launcher reached the screen on its plain
  ground and the wallpaper arrived a moment later -- the wallpaper seemed to
  disappear and come back. The add-on now keeps the page you are leaving on
  the screen until the wallpaper is drawn, then shows the launcher whole. It
  arrives no later than before: about a quarter of a second, measured with a
  4K wallpaper. A launcher without a wallpaper is not held at all, and none
  waits more than a second.
- The same when the screen wakes after a long sleep and the launcher is
  loaded again.
- No panel firmware update is required.

## 4.61.0

- **A memory line in the log, every hour.** Ten minutes after the start and
  every hour after, the add-on writes what the machine still has available,
  what is in swap, how much CPU the host kept from it, what the add-on takes
  in all, and what each screen's browser holds -- with how much it grew
  since the line before and since the first. If stutters come back after
  days and a restart of the VM cures them, the lines before them say whether
  a browser grew, the VM ran short or the host took the CPU back.
- When the machine runs short (under a tenth of its memory available), it
  is said at once, with what holds it, and said again when it has room.
- No panel firmware update is required.

## 4.60.0

- **Tiles that act.** Put a Home Assistant entity where a link's address
  goes -- `light.salon`, `cover.volet`, `scene.cinema`,
  `sensor.salon_temperature` -- and its tile switches the light, opens the
  cover or runs the scene, and shows how things stand: a light lit in colour
  with its brightness, a cover half open, a temperature in figures, a door
  open or closed.
- A lock and an alarm are shown and never acted on: a touch on a screen must
  not open the front door.
- It costs nothing while nothing changes: the add-on follows the entities
  and the screen is told only when one moves. The page holds no token.
- Such a tile is left out of the voice links, so « allume le salon » stays
  Home Assistant's.
- No panel firmware update is required.

## 4.59.1

- **Sharper video and moving wallpapers.** `max_rate` is 4500 by default
  instead of 3000. At 3000 a busy scene was sent soft enough to show blocks.
  The old limit came from esp-hosted 2.x, which dropped data above about
  2.9 MB/s; ESPHome 2026.12 builds with 3.x, which waits instead.
- **An existing install keeps the value it has saved.** To get the new one,
  set `max_rate` to 4500 in the Common settings yourself. If a video then
  freezes for a moment (an older ESPHome on the panel), go back to 3000.
- No panel firmware update is required.

## 4.59.0

- **A press you can see, as on Android.** On the page of links, its Réglages,
  the Files page and the bookmarks, a button shows a circle growing from
  under the finger the moment it lands, held while the finger is down and
  faded when it lifts. A drag that starts on a button takes it away. Sites
  keep their own look.
- A tapped link opens as fast as before: the circle is dropped the moment the
  page starts to leave.
- No panel firmware update is required.

## 4.58.0

- **Go home from any edge.** Besides the corner, a screen can now go home by
  a swipe up from the bottom (as on a tablet), or from the left, the right or
  the top edge towards the middle. From the top it starts on the bar without
  pressing its buttons; from the bottom it can start on the on-screen
  keyboard without typing.
- **Chosen on the screen itself**: Réglages on the page of links, section
  Navigation. It applies at once, without a restart, and is kept in that
  screen's Advanced, where the add-on's form shows the same choice.
- **The panel's own Wi-Fi tuning is now portall's** (panel firmware, needs a
  flash): the ESP32-C6's receive buffers and block-ack windows, and selective
  acknowledgement, are set by the component on any panel with `port:`. The
  `CONFIG_WIFI_RMT_*` and `CONFIG_LWIP_TCP_SACK_OUT` lines can come out of a
  panel's `sdkconfig_options`, and so can `CONFIG_LWIP_MAX_SOCKETS`: portall
  now tells ESPHome about the two sockets it uses.
- The gesture needs no panel firmware update; the Wi-Fi tuning does.

## 4.57.0

- **The add-on's other parts are current too.** HAP-python 5.2.0 (the iPhone
  remote: pairing is checked more strictly and failed attempts are
  rate-limited), Playwright 1.65.2 (two security updates of what drives the
  browser), Pillow 13.0.0 and numpy 2.5.5. Every check was run against them
  first.
- **Debian's security fixes** now come with each automatic Chrome update.
- **A weekly check** opens an issue in the repository when one of these
  pinned parts has a newer version; nothing is installed without being tested.
- **The ESP32-C6 Wi-Fi firmware** can be offered in Home Assistant: the
  documentation gives the four lines for the panel's YAML.
- This update is a full download once more, because the pinned parts sit
  under the browser in the image.
- No panel firmware update is required.

## 4.56.0

- **Chrome stays up to date.** The add-on now carries Google Chrome
  158.0.8127.36, the current one; every release since 4.51.1 had kept
  157.0.8103.50. From now on each release takes the Chrome Google is serving,
  and a daily check publishes a small version of Portall when Google releases
  a new one, which Home Assistant offers like any other update -- or installs
  by itself where its automatic updates are on.
- Such an update downloads Chrome, not the whole add-on. This one is a full
  download once, because the image is laid out for it.
- No panel firmware update is required.

## 4.55.0

- **Choose how a screen goes home: the corner, a swipe from the right edge,
  or both.** `home_gesture` in a screen's *Advanced*. With `right_edge`, a
  swipe from the right edge towards the left brings the screen back to its
  own page, the way a telephone goes back, and the top-left corner is left to
  the page. A tap or a drag up and down the edge still reaches the page.
  Empty is the corner, as before.
- No panel firmware update is required.

## 4.54.0

- **A video now fades into full screen.** When the bar steps aside for a
  video, the screen no longer cuts from the page to the video: for a third of
  a second it blends from what it showed into the full-screen video, about
  eight pictures at 25 a second. A player put in full screen follows in the
  same movement, without a second jump. Leaving full screen is not faded.
- No panel firmware update is required.

## 4.53.1

- **A screen that falls behind is no longer shown pictures seconds late.**
  When a screen took pictures more slowly than they were made, the server
  kept the rest waiting, up to several seconds of them, so touches and video
  arrived late until the screen was restarted. At most 64 KiB now waits on the
  server, so a screen that cannot keep up skips pictures instead. Measured
  against a slowed fake screen: 3.4 s late before, 0.7 s now, the same
  throughput; a screen that keeps up is unchanged.
- No panel firmware update is required.

## 4.53.0

- **A video takes the whole screen.** When a video plays with its sound on
  inside a link -- Jellyfin, Netflix, Orange TV, YouTube -- the bar goes after
  three seconds, and a player inside a page, like YouTube's ordinary site, is
  put in full screen with its own controls. Pausing brings the bar back a
  second later. A muted preview or a camera tile never hides it, and neither
  does a video playing just after a touch.
- **`keep_bar` on a link** keeps the bar over a video, on that link and every
  page opened from it: for a link used for browsing, such as Google.
- No panel firmware update is required.

## 4.52.7

- **Settings on the screen save to the Home Assistant add-on configuration.**
  Apply updates only this page's visual settings, preserving links, tokens,
  service settings and the other screens. A failed Supervisor save reports an
  error and keeps the current page and the editor's draft.
- **Configured wallpapers are no longer hidden by older local choices.**
  Background selection in Files and Settings uses the same add-on option.
  A later configuration edit takes effect after restart. Wallpaper URLs with
  query parameters keep their original addresses, including ampersands.
- Shared-page Reset restores Portall's visual defaults; a screen's own Reset
  restores inheritance from the shared page. Explicit empty backgrounds,
  zero dimming and disabled switches are saved correctly.
- Old local settings are preserved and can be imported explicitly from
  Settings. Standalone Docker/systemd installations retain local preferences.
  Existing background slideshows keep their behavior. No panel firmware
  update is required.
- Preserve existing long wallpaper URLs and paths containing spaces. Invalid
  individual appearance values fall back without stopping the launchers.
  Failed Files actions bring their error message into view, and the
  translation generator keeps the new setting labels.

## 4.52.5

- Restore the 4.52.3 sender, launcher settings and HD rendering behavior while
  investigating a report of intermittent freezes across links, including Home
  Assistant. This reverts the frame-comparison optimization and removes the
  native-size HD experiment introduced in 4.52.4. The YouTube TV MIME fix
  that enabled 1080p is retained.
- Existing browser profiles and sign-ins remain in place when `keep_profile`
  is enabled. No panel firmware update is required. Remove
  `youtube_tv_native_view` from a saved configuration;
  the experimental option is no longer used in this rollback release.
- The reported logs show an outbound write pause while browser playback
  continues. This rollback isolates the recent changes; it does not establish
  their responsibility for that pause.

## 4.52.4

- Reduce the CPU work of finding changed image tiles on every site. For
  contiguous RGB captures, compare eight bytes at a time and reduce complete
  row bands instead of visiting each tile in Python. Other image layouts
  retain element-wise comparison; the selected rectangles and outgoing JPEG
  payloads are unchanged.

- Optional **HD at screen size (experimental)** setting for YouTube TV HD.
  Keep the HD format checks while drawing at the panel's native page size,
  with a virtual screen of at least 1920x1080. Off by default; the existing
  HD layout remains available. Actual YouTube 1080p playback in this new
  mode still needs checking, and no CPU saving is promised.
- Local regressions cover both browser layouts, touch, fullscreen, keyboard,
  navigation and unchanged dirty rectangles and outgoing JPEG payloads.

## 4.52.3

- **YouTube TV format checks in the experimental HD mode.** Validate the
  size, frame-rate and other extended MIME parameters used by TV players,
  then let Chromium decide the actual codec/container support. This lets
  those checks distinguish a valid 1080p format from impossible parameters
  that Chromium otherwise ignores.
- This adaptation is limited to YouTube TV with `youtube_tv_hd` enabled.
  Media diagnostics report when it is installed and a few rejected probes.
  The panel image dimensions and firmware are unchanged.
- Local Chrome fixtures verify valid 1080p queries, rejection of impossible
  queries, native codec decisions, scope and unchanged EME/MediaCapabilities
  APIs. Actual YouTube 1080p playback still needs to be verified on a panel.

## 4.52.2

- Optional **YouTube TV HD (experimental)** under each screen's Advanced
  settings. YouTube TV receives a real browser layout of at least 1920x1080;
  captures are reduced to the panel's current size and touches are mapped to
  the larger layout. Other sites use the native layout. Off by default.
- Media diagnostics report the video dimensions actually decoded. The HD
  option does not force YouTube to provide 1080p: this remains to be checked
  on a real YouTube session. Local browser fixtures cover capture size,
  scrolling, touch, keyboard and navigation; they are not a YouTube benchmark.
- No panel firmware update is required. Drawing a larger browser page uses
  more server resources and does not promise a higher frame rate.

## 4.52.1

- **Settings can be changed from the panel.** Native dropdown menus opened,
  but replayed touches reached the page beneath their options. The appearance
  editor now uses controls drawn inside the page, tested through Portall's
  real touch injector rather than programmatic dropdown selection.
- **Appearance of the page of links** now contains the layout, theme,
  columns, tile styles and colours, clock/date, weather visibility and style,
  robot visibility and wallpaper controls. Apply saves this launcher's
  choices; Cancel leaves them unchanged and Reset restores configured values.
- Settings remains accessible in the classic layout. Existing 4.52.0 theme
  and column choices are kept, and links and account sessions are unchanged.
- Voice services, weather entities and screen-saver activation remain in
  the add-on configuration. No panel firmware flash is required.

## 4.52.0

- **An optional Cinema home screen.** Choose `launcher: layout: dashboard`
  for a left column with the clock, date, assistant robot and weather, and
  large application tiles to the right. The existing layout stays the default.
- **Settings on the screen**, at the bottom left: choose a dark or light
  theme and the number of columns. Choices are saved for this launcher;
  Reset follows the add-on settings again.
- Photos and AList have local vector icons, with no icon service to contact.
- This changes the add-on's home page and requires no panel firmware flash.

## 4.51.2

- **Less work for the panel when only parts of the screen move.** Independent
  moving regions are merged correctly instead of becoming many strips that
  trigger a whole-screen redraw. Fragmented changes in one window can also
  be sent as that window, keeping the rest of the screen untouched.
- Full-screen pictures avoid an unnecessary copy before JPEG encoding.
- Resolution, JPEG quality settings and frame limits are unchanged. A film
  that supplies 25 pictures/s still supplies 25; this update adds no invented
  frames. These changes are in the add-on and require no panel flash.

## 4.51.1

- **Fix a capture freeze where sound keeps playing and touching the screen
  briefly brings the picture back**, reported on Netflix and Orange TV.
  A frame arriving during its acknowledgement could make Portall overestimate
  the browser's frame window and then stop requesting pictures. The frame is
  now removed from that count before sending its acknowledgement.
- This correction is in the add-on; it does not require flashing the panel.

## 4.51.0

- **Notifications on the screens.** Any automation fires `portall_notify`
  with a message, and the screens show it over whatever they show for a few
  seconds -- a film goes on, sound and all. An emoji in front is its icon; a
  touch on it closes it and presses nothing. See *Notifications on the
  screens* in the documentation.
- **"Envoie ça sur mon téléphone".** With voice commands on, the page a
  screen shows arrives on your telephone as a notification of Home
  Assistant's app, and opens when touched. A new *Telephone* setting in
  *1 · Common settings* picks one; empty sends to every telephone with the
  app.
- **Good morning.** *Good morning* in *4*: the first time a screen lights up
  in the morning, its voice assistant says the day's weather and calendar,
  and the screen shows it. Once a day per screen.
- The voice commands switch is now called *Drive the screen by voice*, and
  says everything it does.

## 4.50.1

- **A camera alert cuts the page's sound while it shows.** A film playing
  underneath is not paused; it goes on in silence and is heard again when the
  camera goes, at the volume it had. A volume set from an iPhone meanwhile is
  kept. An announcement played on the screen's own speaker is not cut.

## 4.50.0

- **A camera on the screens when somebody is at the door.** In the new
  *6 · Camera alerts* section, name a sensor -- a camera's person detection,
  a doorbell -- and a camera: when the sensor goes off, the screens you choose
  show the camera live over whatever they show, then go back to exactly where
  they were, after 30 seconds or at a touch. Not shown again for two minutes.
  `wake` lights a dark screen for it and puts it back in the dark if nobody
  touched it. A camera that only gives still pictures, a Reolink for one, is
  shown at about two pictures a second. See *A camera when somebody is at the
  door* in the documentation.
- *Diagnostics* is section 7 now.

## 4.49.0

- **Dictate into the screen by voice.** With `voice_links:` on, *"écris
  recette de crêpes"* types the words into the field the screen is on, and
  *"cherche Les Simpson"* fills the page's search field and sends the search,
  even when nothing was selected. The words never go into the add-on's log.
  See *Dictate into the page* in the documentation.
- **The server works less while something moves on a screen nobody is
  touching.** The browser used to paint up to three pictures for each one a
  screen could take: 22.7 a second for 10.1 sent, measured, now 10.2 for
  10.1. What the screen shows is unchanged.
- **A page's last change could be lost** and the screen stay on the picture
  before it, until the page moved again: it is fetched now. With `stats` on,
  `caught up` counts it.

## 4.48.0

- **Play and pause the video on the screen from any remote.** A car's steering
  wheel and a headset's button, a television remote's or a keyboard's media
  keys, an NVIDIA Shield, the iPhone's Control Centre remote and the new play
  button of `remote: true` all pause or play what is playing on the page, and
  next and previous move along the site's own list. The add-on asks the site's
  own player first, the way a laptop's media keys do, and pauses the video
  itself where a site has none. Needs the panel reflashed for a Bluetooth
  remote; the iPhone remote works with the add-on alone.
- **The iPhone remote's play/pause never worked**, and does now: it was sent to
  the page as a key the browser refuses.
- An automation can pause the film too: `portall.key: pause` in the panel's
  YAML (also `play`, `play_pause`, `stop`, `next_track`, `previous_track`).
- On the panel's side, after reflashing: a remote's key on a dark screen wakes
  it and presses nothing, like the tap that wakes it, and the new `on_key:`
  lets the screen stay on while somebody uses a remote. See *A Bluetooth
  remote, and what it does inside a link* in the documentation.

## 4.47.1

- Nothing changes in how the add-on works. Every file of the add-on now
  carries its copyright and its licence (MIT) at the top, so a file copied
  on its own still says where it came from. The parts that are somebody
  else's -- a few logos and icons -- say so in the same place.

## 4.47.0

- **The add-on is now downloaded ready-built** instead of being built on
  your Home Assistant server. Updates are quicker, and they no longer leave
  the old version's pieces behind: every build kept the previous one's
  layers in Docker's build cache, which nothing clears by itself -- 12 GB on
  one server.
- This update downloads the whole add-on once: about 650 MB (790 MB on a
  Raspberry Pi or another arm64 box). Later updates download only what
  changed.
- What earlier versions left behind is still on the disk. See *Leftovers of
  versions built on the server* in the documentation to clear it.

## 4.46.1

- **The slowdowns since 4.45 are gone.** The sharp picture sent when the
  screen stops moving was the whole screen every time -- 160 to 290 KiB after
  each pause, and the add-on held for up to a quarter of a second while it was
  made, in 16 bits as in 24. Now only what changed since the last sharp
  picture is sent again, it waits until nobody has touched the screen or the
  remote for 1.5 s, and the dither is ten times faster (5 ms instead of 55).
  Measured: 10 to 17 KiB/s instead of 135 to 167 on a screen tapped every
  one to three seconds, and the loop held 50 ms at most instead of 277.
- If you raised `quality` to 95 to fight a blurred picture, 80 is enough
  again: the sharp picture already uses your `quality`, and moving pictures
  at 95 are heavy for the panel.

## 4.46.0

- **No more lines across the buttons and the wallpaper.** They are the screen
  drawing in 16 bits, where a dark gradient shows as bands. Two answers:
  - **24 bits** removes them: `pixel_mode: 24` and `color_depth: 24` on the
    screen's `display:` in its ESPHome YAML, then flash. Portall follows the
    display by itself.
  - **16 bits** hides them: the add-on now dithers the sharp still picture
    when your `quality` is 90 or more.
  See *Lines across the buttons and the wallpaper* in the documentation.
- The screen needs flashing for 24 bits. A screen not flashed again is
  treated as 16 bits, as before.

## 4.45.1

- **A screen whose width is not a multiple of 16** (a Waveshare 7B drawn
  portrait, 600 wide) gets the sharp picture with the colour halved. Its
  decoder lays out a full-colour picture on rows the board does not expect,
  and it would have come out slanted. Every other screen is unchanged.
- `tools/test444.py` in the repository shows whether a screen draws full
  colour: a test card under a grey band (as always) and a green band (full
  colour), in turn. See *A sharp picture once the screen is still*.

## 4.45.0

- **Sharp icons, text and photos on a still screen.** Half a second after the
  last change, the screen is sent the page once more, captured without loss
  and in full colour, at your `quality`. Before, every picture had its colour
  at half resolution -- the browser does that whatever the quality, even at
  100 -- and the quality lowered by `max_rate` during motion stayed on the
  last picture. Motion is unchanged; a still screen gets one sharp picture,
  then nothing. A `quality` raised to 95 to fight this may no longer be
  needed: try 80 again, which keeps motion lighter.
- The screen's `max_frame_bytes` must hold it: every example uses 300000 or
  more. A screen left at 131072 gets it lighter and the log says so once.
- `sharp` in a screen's *Advanced* turns it off, should a screen not show it.

## 4.44.0

- **You choose where everything goes on the screen saver.** The time, the
  date, the weather and the avatar each get a place (9 of them: the corners,
  the middle of each edge, the centre), a size (small to huge, the same as
  the page of links) and a colour. They were fixed before: the time at the
  bottom, bigger than "huge", the date and the weather beside it.
- New defaults: the time and the date at the top left, the weather at the top
  right, the avatar at the bottom right, all medium and white.
- **A veil** (`shade`: none, light or strong) darkens only the corners where
  something sits, instead of the bottom half of the screen.

## 4.43.1

- **The page of links keeps its own wallpaper with the screen saver on.**
  The slideshow's pictures by address used to replace it; they are now shown
  only by the screen saver. A page of links with no wallpaper of its own
  still shows the first picture, still.

## 4.43.0

- **The slideshow is a screen saver now**, as on a PC or a tablet. After a
  few minutes without a touch (`after`, 2 by default) the pictures come up
  full screen with no links, over whatever the screen shows. The time, the
  date, the weather and the avatar are shown over them, each one only if
  you leave it on. A touch takes the screen back to exactly where it was,
  pressing nothing. It waits while something plays with its sound on. When
  the screen goes dark it stops altogether, and a touch wakes the screen on
  its normal page.
- With a screen saver, the page of links keeps its first picture still
  behind the links. `after: 0` gives the old behaviour back (the pictures
  changing behind the links, no screen saver).
- Set the screen's own backlight timeout (its ESPHome YAML) longer than
  `after`, or it goes dark before the pictures are seen.

## 4.42.1

- **Common settings come first on the form**, above My screens: they apply to
  every screen listed under them. The sections are renumbered in the order
  they are shown -- 1 Common settings, 2 My screens, 3 Shared links, 4 Look of
  the page of links, 5 A screen's own page of links, 6 Diagnostics.
- Inside Common settings, the fields go from the plainest to the most
  technical: language, keyboard, staying signed in, pictures per second,
  quality, maximum rate, iPhone remote, and the network port last.
- **Statistics, Follow videos and Show every touch** were also asked twice,
  in Diagnostics and in each screen's Advanced. They are in Diagnostics only
  now; a screen's own value is named in the log at start.

## 4.42.0

- **No more doubled settings.** Network port, pictures per second, quality,
  maximum rate, on-screen keyboard, staying signed in and language were
  asked both in Common settings and again in each screen's Advanced, under
  the same names. They are now in **Common settings only**, once for every
  screen. Pictures per second, quality and rate can still be set per link.
- A screen that had its own value there loses it and takes the common one;
  the add-on's log names it at start (`its own fps: 15 under Advanced is no
  longer read`), so it can be copied into Common settings.

## 4.41.1

- **A link with a television user agent says it on everything.** Only the
  first request of YouTube's television page said it was a Tizen
  television; everything the page asked for afterwards -- its scripts, the
  pairing a cast goes through -- said it was Chrome on a computer, and the
  Chrome details went with every request, a television's included. The whole
  page now says the same thing. **Not tried on YouTube itself**: nothing here
  reaches it. If it still shows the ordinary site, the log now says so in a
  line starting `Agent:`, with where YouTube sent the screen.

## 4.41.0

- **Scrolling like a tablet, on trial: `glide` in a screen's Advanced.** A
  page flicked with a finger carries on after the finger lifts and slows
  down, as on a telephone. A finger laid on it stops it without clicking
  anything; a finger that stops before lifting does not glide. Off by
  default.

## 4.40.2

- **A link that opens in a new tab now opens on the screen.** Google News
  opens its articles in a new tab, and a screen shows one page: the tab
  loaded out of sight and the article list stayed. The same for any link a
  site opens in a new window. The page is now shown on the screen itself,
  and the bar's back returns to the page it was opened from. A download
  opened that way is still kept in Files, once.

## 4.40.1

- **The log no longer calls a stopped player an error.** A site that stops
  its own player by emptying it (Google News does it with its podcast
  player) was logged as `Media: error format not supported`, line after
  line, which looks like a video the screen cannot play. It is not logged
  any more.
- **And a real one is no longer hidden.** A file the browser really cannot
  play was reported only if nothing else had been logged in the 400 ms
  before it, and a new video always announces itself just before, so the
  one line naming the cause was often the one dropped. Each error is now
  logged once per player.
- **The DNS hint says less.** An address that does not resolve was always
  blamed on Home Assistant's DNS; on a news site it is usually an advert's
  address that no longer exists. The line now says both, and to look at the
  DNS only if a page or a video stops at the same moment.

## 4.40.0

- **Your Chrome bookmarks on the screen.** The bar above a site now has a
  **★** after ← ⟳ ⌂. It opens a page listing the bookmarks Chrome keeps in
  this screen's profile, folder by folder. Tap one to open it, signed in as
  if you had typed its address, and ← brings you back to the list. The log
  says at each start how many the screen's profile holds.

## 4.39.2

- **A screen being signed in no longer stays frozen when you leave the
  page.** While the Portall page signs a screen in, that screen's picture
  stops; leaving without pressing Terminé (closing the tab or the app) kept
  it stopped for up to 20 minutes, which looked like the add-on had hung.
  It now ends by itself 3 minutes after nobody has the page open, and the
  screen starts again. Google's step in the Google app still has time.
- **Pages inside a frame from another site saw the screen's browser named
  "HeadlessChrome".** The browser hid that word on the page itself but not
  in a frame from another site, or in that frame's workers -- which is how
  Google Photos plays a video, through YouTube's player. It now says the
  same thing everywhere. Whether this is what stopped Google Photos videos
  is not known yet: try one again after this update.

## 4.39.1

- **A site you pinched on the telephone is no longer small on the screen.**
  Pinching in the sign-in page zooms that site in Chrome, and Chrome kept the
  zoom for the screen too: Google appeared at about two thirds of its size,
  and every tap landed beside what you touched. The screen now clears any
  saved zoom each time it starts, so the page fills it again and taps land
  where your finger is. Restarting the add-on after this update is enough.

## 4.39.0

- **New icons for Files and the web.** The Files tile is a blue app icon
  with an open folder, and a tile named `web`, `internet` or `navigateur`
  is a green-to-blue one with a compass. Both are Material Symbols glyphs
  (Apache 2.0) on a rounded badge.
- **Signing a screen in from a telephone is readable now.** The browser on
  the Portall page opens at the telephone's own size and sharpness, so
  nothing needs zooming. An address field above it opens any site, and
  Back, Reload and the start page are beside it.
- **Once a screen is signed into Google, the page just says so.** Each
  screen reads `● Connecté à Google` or offers `Se connecter à Google`. No
  browser opens unless you ask for one. `Se déconnecter de Google` (tap it
  twice) stops that screen for a moment, removes its Google and YouTube
  cookies, and starts it again.
- **Downloaded files are no longer listed on the Portall page.** They are
  still kept, and you use them from the Files tile on the screen.

## 4.38.0

- **One face for the launcher's avatar, and it looks like EMO now.** A
  little robot whose head is a dark screen, with headphones on and two big
  glowing blue eyes. The eyes change shape for each expression: two arcs
  when it is content, `> <` when it laughs, red and slanted when it is cross,
  drooping when it is sad, half shut at night, hearts, spirals. When it
  looks to one side, the eye on that side grows. Its headphones light up
  while the voice assistant listens.
- **The other faces are gone**: mochi, robot, cat, bear, ghost and orb.
  `avatar_shape` is no longer a setting; a value you had saved is ignored,
  and Home Assistant may mention it once in the log as an unknown option.
  `avatar: true` gives this face.

## 4.37.4

- **About 410 MB less on an amd64 machine.** The add-on installed two
  browsers, Google Chrome and Playwright's own Chromium, and used Chrome.
  Playwright's Chromium is now installed only where Chrome cannot be (a
  Raspberry Pi, any arm64 box). The fonts and libraries both need are still
  installed. This update rebuilds the image once, so it takes a few minutes
  longer than usual.
- **The `Disk:` lines now say what is inside the big ones**: the folders of
  the system, and of each screen's browser profile.

## 4.37.3

- **The add-on says how much room it takes.** A minute after it starts, and
  once a day, its log says what it takes on the server's disk: the add-on
  itself (Chrome, Playwright's Chromium, Python, the rest) and its data (each
  screen's browser profile and downloads).

## 4.37.2

- **The Wi-Fi and Bluetooth icons are at the top right, and smaller.**

## 4.37.1

- **The Wi-Fi and Bluetooth icons appear with nothing to set.** 4.37.0
  needed `esphome_device:`, a setting the form never shows, so nothing
  appeared. The add-on now finds the screen's ESPHome device in Home
  Assistant by the screen's address. `esphome_device:` is still there for a
  screen Home Assistant reaches by another address.
- **They are at the top left**, in a row of their own above the clock, and a
  little larger.

## 4.37.0

- **The screen's Wi-Fi and Bluetooth on its launcher.** Give a screen its
  ESPHome name (`esphome_device:` under its **advanced**) and its launcher
  shows a Wi-Fi icon while it is on the network -- with bars if its YAML has
  a `wifi_signal` sensor -- and a Bluetooth icon while a speaker or a
  controller is connected. Read from Home Assistant, nothing to change on the
  screen.

## 4.36.5

- **Home Assistant without a token is recognised reliably too.** Right after
  a tile was tapped, the check could read the launcher still on its way out
  and decide for good that Home Assistant was an ordinary site, so the bar
  stayed above it. The answer now only counts if it comes from the new page.
- The log says at startup where the bar is never shown: `Bar: never shown on
  http://homeassistant:8123 ...`.

## 4.36.4

- **No bar above Home Assistant.** Opened from a launcher's tile, Home
  Assistant had the ← ⟳ ⌂ strip above it like any other site, taking room
  from a dashboard that has its own arrows. It is never shown there now:
  Home Assistant is recognised by the token its link carries, or by its own
  page when it has none.

## 4.36.3

- **Downloading no longer sends the screen back to its launcher.** With Google
  Chrome -- what an amd64 Home Assistant box runs -- a download closed the
  page the moment it began, the screen was restarted on its launcher, and
  nothing was kept (reported on a wallpaper from 4kwallpapers.com). The
  browser no longer downloads anything itself: the add-on fetches the file
  with the page's own cookies, so signed-in sites work too, including files a
  page makes itself.
- **If the browser does stop under a screen, it comes back on the page it
  was showing** rather than on its launcher -- when it restarts within three
  minutes. Stopping or restarting the add-on still starts every screen on its
  own page.

## 4.36.2

- **The corner mark goes away quickly.** The faint quarter circle in the
  top-left corner, which shows where to hold to go home, stayed five seconds
  on every page; it now shows for a second and a half.

## 4.36.1

- **A folder icon.** `icon: dossier` -- or `fichiers`, `folder`, `files` --
  is 📁 now. 4.36.0's own example used `dossier` and there was no such name,
  so the tile showed the word instead.
- **Accents do not matter in an icon's name**: `téléchargement` works as
  well as `telechargement`.

## 4.36.0

- **A Files page on the screen.** A link whose url is `files` opens a page
  listing everything the screens downloaded. A picture is shown, a film or a
  song plays, a PDF or a text is shown -- on the screen itself.
- **Make a download the wallpaper.** A picture or a film from the Files page
  becomes the launcher's wallpaper at once, and stays it across restarts;
  removing it brings back the wallpaper set in the options, which are never
  changed.
- **Delete a download from the screen**, with a second touch to confirm.

## 4.35.0

- **The keyboard comes up when a field is touched, again.** The bar of 4.34
  was drawn over the top of the page, exactly where a search box usually is:
  touching Google's search field pressed **⟳** instead, so the keyboard never
  came up. The bar now has a strip of its own above the site, like a browser's
  toolbar, and shows the site's address beside its buttons. The two can no
  longer overlap, and the bar no longer comes and goes. Holding **←** goes to
  the launcher, as holding the top-left corner always has.
- **The keyboard no longer stays behind on another page.** After **←** on a
  site that changes page without reloading, the keys could stay drawn and
  dead; after a page went somewhere else by itself, an invisible keyboard
  could swallow touches along the bottom of the screen. Both are fixed.
- **The keyboard no longer pops up by itself** on a page that focuses a
  field when it opens. As on a telephone, touch the field and it comes up.
- **Downloads are kept.** A file a page downloads is saved for that screen,
  the bar says so, and it can be fetched or deleted from the add-on's page
  (**Portall** in Home Assistant's sidebar) on a telephone or a PC. They are
  not put into the add-on's backups.

## 4.34.1

- **The bar stays inside the link, like a browser's.** **⌂** now goes to the
  link's own first page -- `https://www.google.com` for a Google link -- not to
  the launcher; the corner still takes you to the launcher. **←** goes back
  within the link and stops on its first page instead of falling back to the
  launcher, and it now works on sites that move within one page (it used to
  send them home). A link opened by voice from inside another link starts
  where it was opened.

## 4.34.0

- **Back, Reload and Home on the screen, inside a link.** Open a link -- Google,
  Jellyfin, any site -- and a small bar appears at the top of the screen:
  **←** goes back a page, **⟳** reloads it, **⌂** returns to the screen's own
  page (the launcher). It shows for five seconds when a page opens and again
  each time you touch the screen, then gets out of the way. It never shows on
  the screen's own page, and pressing it never clicks the site underneath.
  `--no-nav-bar` on a panel's command line turns it off.

## 4.33.1

- **Back, Reload and Home buttons above the sign-in Chrome.** Chrome's own
  arrows are drawn for a computer and come out a few pixels wide on a
  telephone. **←** goes back a page, **⟳** reloads it, **⌂** goes back to
  Google's sign-in page.
- **Done really closes Chrome now.** The command that was meant to close it
  never reached it, so Done waited ten seconds and then stopped it by force,
  which can lose what was just signed into. It now closes Chrome the way a
  person does, in about a second, and the sign-in is written out as it
  closes.

## 4.33.0

- **Sign a screen into Google, or any site, from your telephone.** Open the
  add-on's **Open web UI** (it works in the Home Assistant app on a
  telephone), press the screen's name, and a real Chrome opens on that
  screen's profile **with an address bar**. Sign in with the telephone's
  keyboard and press **Done**: the screen comes back signed in. Google refuses
  to sign in the panel's own browser because a program drives it; this Chrome
  has nobody driving it, and the panel then uses its session. The screen's
  picture stops while you sign in. Not yet tried against Google itself -- the
  first try on your panel says.

## 4.32.0

- **Links that let the wallpaper show.** Three new settings in section 3,
  and in each screen's own launcher in section 4:
  - **Links' ground** (`tile_background`): `transparent` draws only the
    icon, in its own colours, and the name. A press and the frame of a
    remote still show.
  - **Size of the links** (`tile_size`): `small` (80 %) or `tiny` (65 %).
    The button, its icon and its name shrink together.
  - **Colour of the links' text** (`tile_text_color`): the same list as the
    clock's colour -- `black` on a pale wallpaper, for example.

  Left at `solid`, `medium` and `theme`, nothing changes.

## 4.31.4

- **Fixed: 4.31.3 stopped the add-on every time a panel came home** on a box
  running Google Chrome ("Screencast is already active"). It restarted by
  itself five seconds later, which is what the panel showed. Sorry.
- **Coming home by the corner is quicker**: hold it for **0.6 s** instead of
  a full second, and the launcher's first picture now reaches the panel as
  soon as it is drawn instead of after a 150 ms wait. Measured from the
  finger landing on the corner to the launcher on the panel: about 0.65 s,
  against 1.2 s in 4.31.3. The sideways swipe out of the corner needs no
  hold at all and is quicker still.

## 4.31.3

- **A tile opens as soon as it is touched.** A tapped tile used to wait for
  the add-on to release the pressed button before the link was opened. It is
  handed over the moment the button goes down now: measured from the finger
  lifting to the first picture of the new page, about 50 ms against about
  150 in 4.31.2. A link opened by voice or by a remote starts in about 43 ms
  instead of 40 to 80.
- **Coming home takes half the time to settle**: the launcher is given
  150 ms before its first picture instead of 300.

## 4.31.2

- **A link starts showing at once.** Opening a link used to wait until the
  site had finished loading its page before the panel was sent anything, so
  the launcher stayed frozen for the whole load and then the page appeared
  in one go -- which looked like the add-on had hung. The panel now shows the
  page as it loads, from the first thing the site paints: measured at 40 to
  60 ms after the tap instead of the full load time, with the finished page
  arriving as early as before. How long the site itself takes to load is
  still the site's.

## 4.31.1

- **The "Screen in use" switch now shows on every screen.** Screens saved
  before 4.31.0 had no value for it, so the form did not show it. At its
  next start the add-on writes it, switched on, into every saved screen that
  lacks it -- once, and nothing else in your configuration changes
  (`!secret` values stay as they are). Close and reopen the Configuration
  page to see it.

## 4.31.0

- **A switch per screen: `enabled`.** Switch a screen off under My screens
  and the add-on stops looking for it -- for a reflash, a repair or a screen
  you have unplugged -- and keeps its settings and everything signed into on
  it for when you switch it back on. If you do not see the switch, turn on
  "Show unused optional configuration options" at the top of the
  Configuration page, or add `enabled: false` under that screen in Edit in
  YAML. Screens set up before this update are on.

## 4.30.3

- **The temperature takes a colour**, like the clock and the date: Launcher >
  Weather > Temperature colour, or `weather_color` on one screen's own page.
  `theme` keeps it as it was. The sky's picture keeps its own colours.

## 4.30.2

- **`max_rate` is 3000 by default**, up from 2400: a busy video stays
  sharper. **An add-on already installed keeps the value it has saved**, so
  set it yourself: Configuration > Defaults > Maximum rate, 3000. If a video
  freezes for a moment now and then, go back towards 2400.

## 4.30.1

- **`orb` has its black face.** The eyes now sit on a black disc inside the
  coloured ring, as in the original animation.

## 4.30.0

- **A new avatar, `orb`.** A glossy ball with two eyes whose colour says
  what it is doing: violet-blue at rest, green while the voice assistant
  listens, a turning white ring while it thinks, mint and pink while it
  answers, yellow with a ! when you start moving it, red after five taps. It
  jumps when you tap it or when it says hello. Choose it with `avatar_shape:
  orb` on the launcher, or on one panel's own launcher.

## 4.29.5

- **Updates install much faster.** Until now every update of the add-on
  downloaded its browsers again -- several hundred megabytes, and minutes of
  unpacking on a Raspberry Pi -- even when only a few lines had changed. The
  browsers are now kept between updates and only fetched again when the add-on
  moves to a new browser version. This update itself still downloads
  everything once.

## 4.29.4

- **Google, Brave and Orange have their logos.** Put `google`, `brave` or
  `orange` (also `orange-tv`, `livebox`) in a link's icon field. Google's is
  one colour, its blue, rather than its four -- the logo collection the
  add-on carries has one colour per mark. On a light theme Orange's square
  is drawn in the text colour: that orange is too pale against white to be
  made out.

## 4.29.3

- **Unraid stays signed in when you press its tile.** Its login cookie is
  only sent when you arrive from Unraid itself or type its address, never
  from a link on another page -- and the launcher is another page. So the
  tile always opened on the login screen. The add-on now opens a tile's
  address itself, which counts as typing it, and the login goes with it.
  Nothing changes when the launcher is opened in an ordinary browser.

## 4.29.2

- **Unraid, and other sites that sign you in "for the session", stay signed
  in** when the add-on or Home Assistant restarts. Their login is a cookie
  with no expiry date, and the panel's browser threw those away every time it
  was restarted. Sign in once more after this update; it stays after that.

## 4.29.1

- **Pixel talks with a mouth, and listens with its ears.** The bars that
  stood under its eyes looked like a VU meter. While the voice assistant
  answers, a small mouth now opens and closes; while it listens, its ears
  light up in the colour of its eyes.

## 4.29.0

- **A sixth avatar, `pixel`**: a little white robot whose face is a screen,
  with two glowing eyes that change shape. It is content, winks or has
  hearts for eyes when you tap it, laughs after three taps and gets cross
  after five, is dizzy when dragged fast, shows bars while the voice
  assistant listens and answers, looks suspicious when it heard nothing it
  could use, sweats in the heat, turns its eyes pale blue in the cold, and
  is tired at night. Choose it with `avatar_shape: pixel`.

## 4.28.0

- **The page's sound can arrive at your panel's own rate, so the panel no
  longer converts it.** Set `sample_rate: 44100` on `portall:` in the
  panel's YAML, point `speaker_id:` straight at the mixer input and remove
  the resampler in front of it: the panel asks the add-on for 44100 and the
  add-on captures at it. That resampler is what the wake word starved into
  "the speaker is not draining". Update the add-on first, then flash; see
  the Documentation tab.
- **The avatar is curious**: its pupils grow when it looks to one side.
- **The avatar says hello when the screen comes back on**: a smile and
  "Bonjour", "Bonsoir" or "Hello" in a bubble.

## 4.27.1

- **"Ouvrez Home Assistant" and "ouvre-moi Jellyfin" open the link**: the
  voice sentences only knew the "tu" forms, so "ouvrez", "lancez",
  "affichez", "montrez" and "mettez", and "moi" after any verb, missed every
  link.

## 4.27.0

- **The avatar has a body, and you choose which**: `avatar_shape:` is
  `mochi` (a soft ball, the default), `robot`, `cat`, `bear` or `ghost`,
  on the launcher and on each panel's own. No more rectangle behind it.
- **It looks at what you do**: at the tile a remote or a gamepad chooses,
  and towards where a finger lands.
- **It dresses for the weather**: sunglasses when it is clear and hot, a
  cloud when it rains, a snowflake and rosy cheeks when it is cold.
- **It shows the voice assistant**: waves while it listens, a bubble while it
  thinks; the robot lights its antenna instead.
- **It dozes at night**, from 22 h to 7 h.
- **It opens the link you ask for**: "ouvre Jellyfin" on the launcher, and
  the face looks at the tile, the tile goes down, and the link opens.
- Still moved with a finger, still where you left it, still costing a few
  small pictures a minute on a launcher nobody touches.

## 4.26.3

- **The avatar's eyebrows are pointed, like your LVGL panel shows them**:
  full and round at the nose, running to a point at the outer end.

## 4.26.2

- **The avatar's eyes are round, like your LVGL face**: a round white eye, a
  large blue iris with a darker ring, an oval pupil and two highlights, and
  the closed eye drawn as the same arc. The eyebrows keep the fine stroke of
  4.26.1, sized to the new eye.

## 4.26.1

- **The avatar's eyebrows are drawn the way your LVGL face draws them**:
  narrower, finer, and closer to the eye -- nine tenths of the eye's width, a
  stroke a tenth of it. How each expression moves them is unchanged.

## 4.26.0

- **Other words to say for a link, `voice:`.** When the voice assistant keeps
  mishearing a name -- *"gelée fine"* for Jellyfin -- write what it hears in
  that link's `voice:`, separated by commas, and saying it opens the link. The
  panel's log line `Speech recognised as: "..."` shows what it wrote. A word
  that is already another link's name is left out, and the log says so.

## 4.25.2

- **Links by voice work when the wake word is written into the sentence.**
  The speech recognition often hands over *"Ok Nabu, ouvre Netflix"* with the
  wake word still in it, and that sentence matched nothing, so the
  assistant's AI answered instead. Whatever comes before the verb is now
  ignored. Restart the add-on once so the automation is rewritten.

## 4.25.1

- **Links by voice understand more ways of saying it.** *"Ouvre la page de
  Home Assistant"*, *"lance l'appli Jellyfin"*, *"ouvre l'Home Assistant"*,
  *"ouvre HomeAssistant"* and *"… s'il te plaît"* now open the link as well.
  The link's name still has to be said, so nothing else is taken away from
  Home Assistant. Restart the add-on once so the automation is rewritten.

## 4.25.0

- **Open a link by voice.** Turn on **`voice_links`** under the launcher and
  say *"ouvre Jellyfin"*, *"lance YouTube"* or *"retour à l'accueil"* to the
  panel's voice assistant. The add-on writes one automation into Home
  Assistant for it, *Portall : ouvrir un lien à la voix*, and keeps it in
  step with your links -- nothing to paste. It names your links exactly, so
  "ouvre le volet" still opens your covers. With several panels, each one's
  `avatar_voice` says which voice assistant is its own.
- An automation or a script can open a link too: fire the event
  `portall_open` with `link:` and `panel:`.

## 4.24.1

- **The face's eyebrows move.** They were a dark grey that barely showed on
  the face's dark ground, and stayed put while it smiled or answered. They
  are the lighter colour of the original kawaii face now, and each
  expression places them the way the original does: raised when it listens,
  lifted a little when it answers, tilted while it thinks, and at rest they
  lift now and then.

## 4.24.0

- **The face follows the voice assistant.** With **`avatar`** on, the face
  now listens (eyes wide), thinks, and smiles while the answer is spoken,
  following the panel's voice assistant as Home Assistant sees it. Nothing to
  set when Home Assistant has one voice assistant; with several, put this
  panel's in the new **`avatar_voice`** (`assist_satellite.…`). The add-on
  reads it itself, so nothing about it changes when ESPHome does.
- **A voice assistant for the Guition, whether its sound goes to Bluetooth
  (`yaml/guition-voice-bluetooth.yaml`) or to its own loudspeaker
  (`yaml/guition-voice.yaml`)**, in the repository: wake word on the panel, Assist, the answer on the panel's
  speaker, with portall. It explains why a voice assistant never heard
  anything on that board: the microphone and the speaker share one I2S bus,
  and ESPHome gives it to one of them at a time -- a speaker with
  `timeout: never` kept it for ever. Validated with ESPHome, not yet run on a
  board.

## 4.23.0

- **A face on the launcher.** Turn on **`avatar`** under *Launcher*, or on a
  panel's own launcher: a small animated face the size of a button appears in
  the bottom right corner. Slide it with a finger to put it anywhere; it stays
  there, across restarts. A tap makes it smile. It blinks and glances now and
  then and is otherwise still, so it costs almost nothing on the network. The
  face is Eric Nam's *lvgl_kawaii_face*, redrawn for the launcher. Next, it
  will follow the panel's voice assistant.

## 4.22.2

- **The white corner that says "hold here to go home" now shows on every page
  a link opens**, for five seconds, the way it does when the add-on starts.
  It used to show only at start and on coming home, so inside a link -- the
  one place it is needed -- it had faded on the launcher and never came back
  until a restart. It has nothing to do with `focus_color`.
- **Every icon on the launcher is as big as Reolink's.** Logos and emoji now
  fill their whole square (74 px) instead of 43-50 px inside it, and lose the
  tinted square behind them, as Reolink's already did. Letters typed as an
  icon (`AB`) and the dot of an empty icon keep their size and their square,
  since at full size they would be cut off.

## 4.22.1

- **Up on Netflix goes up one row per press, and the chosen row is always
  visible.** Netflix keeps its menu fixed across the top of the page while
  the rows scroll underneath. Going up, the selection went back and forth
  between a row hidden behind that menu and *Mon Netflix* in the menu -- one
  row every two presses, with the frame out of sight half the time. It stays
  among the rows now, each row comes into view *below* the menu, and the menu
  is reached only once the rows run out, with the page shown from the top.
  The same holds on any site with a fixed header.
- **The log no longer repeats `Keyboard: nothing here takes text` on every
  arrow press.** Each thing the selection lands on is named once.

## 4.22.0

- **The link a remote or a gamepad is on can now be seen on a light page.**
  A new setting, **`focus_color`**, under *Launcher* and on every panel's own
  launcher: the colour of the frame around the chosen link, from the same
  list as the clock's colour. `theme` keeps it as it was; on a light theme or
  a pale wallpaper pick `black` or `yellow`.
- **With `tiles: buttons`, the chosen button had no frame at all** -- only a
  thin border changed colour, because the button's shadow replaced the
  frame. It has the frame now, whatever the colour.

## 4.21.2

- **One arrow press is one move again on sites that move the focus
  themselves.** On a page that moves the focus by itself without saying so,
  the add-on's arrow fallback moved it a second time, so every press skipped
  a row. It now leaves such a page's move alone.
- **The log says what became of the arrows on each site**, once per site:
  `Arrows on www.netflix.com: ...` names whether the site moves the focus
  itself, throws the arrows away, has nothing reachable in that direction, or
  fights the fallback. That line is what to send when a remote does nothing
  on a site.

## 4.21.1

- **`max_rate` is now a real ceiling.** In 4.21.0 a scene so heavy that it
  was still over the limit at the lowest quality (25) went over it anyway --
  measured on a panel at 2400: two windows at 2759 and 2854 KiB/s, with the
  picture frozen for a quarter of a second. Now the next picture waits the
  few milliseconds the link needs instead, so that scene loses a few pictures
  a second and the rate never goes past `max_rate`. `fps: 30` can stay on a
  video link. With `stats` on, `12 held` at the end of a line counts the
  pictures that waited.

## 4.21.0

- **Steadier video on ESP32-C6 panels.** New setting **`max_rate`** under
  *Common settings*, 2400 KiB/s by default, and on every link. A busy video
  scene is now sent a little softer so the panel's Wi-Fi is never asked for
  more than it can take; the quality comes back as soon as the scene is
  simpler, and the number of pictures a second does not change. Before, a
  busy scene went past what the ESP32-C6 carries and froze the picture and
  the sound for a third of a second at a time. `0` turns it off. With `stats`
  on, `quality 38-50` at the end of a line shows it working.

## 4.20.1

- **Icons are full size again.** 4.19.7 and 4.20.0 made the icons smaller
  on narrow tiles and on buttons. They are back to the size they have
  everywhere else, at every column count and in both shapes. Only the
  words and the spacing shrink on a narrow tile now, so no word is cut and
  four columns are no taller than before. A button can be a little taller
  than 150x100 so the full-size icon and a two-line name fit.

## 4.20.0

- **Links can be buttons.** A new setting, **`tiles`**, under *Launcher*
  and in each screen's own launcher: `cards` (as before) or `buttons` --
  smaller buttons with the icon on top and the name underneath, like a
  panel built with LVGL, pushed down when pressed. A button keeps its size
  instead of filling the row, and does not show the description. Nothing
  changes unless you choose `buttons`.

## 4.19.7

- **Four columns are compact again.** 4.19.6 put the icon above the name
  on every narrow tile, which made four columns a third taller than before.
  At four columns the icon now stays beside the name and both shrink a
  little to fit, so no word is cut and the tiles are no taller than with
  three. Only five and six columns put the icon above the name. One to
  three columns are unchanged.

## 4.19.6

- **Tile names are no longer cut in the middle of a word.** With 4 to 6
  columns, a tile was too narrow for its name to sit beside the icon, and
  names came out as "Jellyfi n" or one letter per line. A narrow tile now
  puts its icon above its name, like apps on a phone, and sizes the text to
  the tile. Wide tiles look exactly as before. Checked at 1280x800,
  1024x600 and 800x1280 with 3 to 6 columns: no cut word, no tile off the
  screen.

## 4.19.5

- **Stereo sound for a panel, as a test.** A panel's *Advanced* gains
  **`stereo`**: the page's sound goes out in two channels instead of one, at
  192 KiB/s instead of 96. Off by default, so nothing changes unless it is
  turned on. **Flash the panel with the latest `portall` first** -- an older
  board plays stereo at half speed -- and give the speaker at the end two
  channels (`num_channels: 2` on a Bluetooth speaker). See *Stereo* in the
  documentation.

## 4.19.4

- **The iPhone's volume buttons and mute now work on the HomeKit remote.**
  The accessory had no speaker, so the widget had nothing to send them to --
  the one control that did nothing. They now turn the page's sound on that
  panel up and down, in ten steps, and mute it; unmuting returns to the same
  level, and volume-up while muted unmutes. The level is kept by the add-on,
  so a panel whose sender restarts does not come back at full volume. The
  panel's own volume slider in Home Assistant is separate and unchanged.
  Nothing to do: the accessory announces that it changed, so the iPhone reads
  it again by itself. If the volume still does nothing after the update,
  remove the panel from the Home app and pair it again once.

## 4.19.3

- **Swiping sends up to 45 pictures a second instead of 30.** For the two
  seconds after the screen is touched, the limit was 30; with 4.19.2 making
  30 really mean 30, that limit was what still held a swipe back. It is 45 now.
  Measured against a panel that never makes the add-on wait: 30 pictures a
  second before, 36 to 39 after, and no more above 45 because there the
  browser decides. On a slow link nothing changes. A link with its own `fps:`
  still caps it, so a film is not affected.
- **Documentation:** the Configuration page's YAML view does NOT pass unknown
  settings through to the sender, as DOCS.md used to say. Home Assistant
  removes any option the add-on does not declare.

## 4.19.2

- **Up to a quarter more pictures a second while something moves.** The frame
  limit restarted from whichever turn of the sender's loop noticed a new
  picture, and the loop looks only every fifteen milliseconds or so -- so every
  interval was rounded up: at `fps: 30` the panel received about 23.6 pictures
  a second even when nothing else was short. The limit now keeps to its
  schedule. Measured against a panel that never makes the sender wait: 23.6 ->
  30.0 at 30, 13.9 -> 15.0 at 15, the longest gap no longer; unchanged on a
  slow link, where the link is what decides. Nothing to configure.

## 4.19.1

- **The settings page speaks French (and English), in six numbered sections.**
  Reported as not organised: the form showed raw keys -- panels, links,
  launcher, launchers. Every setting now has a name and a one-line
  explanation, down to the fields inside a screen or a link:
  🖥️ 1 · Mes écrans, 🔗 2 · Liens communs, 🎨 3 · Apparence de la page de
  liens, 🧩 4 · Page de liens propre à un écran, ⚙️ 5 · Réglages communs,
  🐞 6 · Diagnostic. The page follows Home Assistant's language. Nothing you
  have saved changes: the names are what the form shows, the keys in
  **Edit in YAML** are the same as before.

## 4.19.0

- **Each panel its own launcher, entirely.** Asked for as each panel having
  its own links, buttons, columns and every launcher option, independent of
  the others. A new list, `launchers:`, takes one entry per panel -- `panel:`
  names it -- with its own `links:` and any launcher setting: `theme`,
  `columns`, `align`, the clock, the date, the weather, the background and the
  slideshow. What an entry leaves out is the house launcher's. Each panel's
  launcher is served on its own, so its wallpaper and weather are its own too.
  A panel with no entry shows the house's `links:` and `launcher:`, exactly as
  before -- nothing already configured changes.
- **Removed: `links:` on a panel (4.18.0) and `columns:` under a panel's
  `advanced:` (4.17.0).** Both are an entry under `launchers:` now. If you set
  either, move it there; Home Assistant drops the old fields with a warning in
  its log and the add-on still starts.

## 4.18.1

- **The log says how to choose a panel's links.** Reported as not working on
  4.18.0, from a configuration whose panels had no `links:` line at all --
  so every panel showed every link, which is what an empty choice means.
  The field is optional, so the form never shows it. At startup a panel that
  chooses nothing now says so and names the line to add under it.

## 4.18.0

- **Each panel chooses its own links, in its own entry.** Reported on 4.17.0:
  each panel still did not have its own links chosen independently. 4.17.0
  put the choice on each LINK, as a list of panels, so changing what one
  screen shows meant visiting every link. A panel now takes `links:` -- the
  names of the links it shows, separated by commas -- and every panel chooses
  on its own. Left empty it shows every link, as before. A name that matches
  no link is said in the log at startup.
- **`panels:` on a link is gone.** If you set it in 4.17.0, move the choice to
  the panels' own `links:`. The Supervisor drops the old field with a warning
  in its log; it does not stop the add-on.

## 4.17.0

- **Each panel shows its own links.** Reported: with several panels, every one
  showed every link. A link now takes `panels:` -- a panel's name, or several
  separated by commas -- and appears on those panels only. Left empty it
  appears on every panel, exactly as before, so nothing already configured
  changes. A name that matches no panel is said in the log at startup rather
  than silently hiding the link.
- **Each panel its own number of columns.** Reported: four across suits a
  1280x800 and not a 1024x600. Measured in the add-on's own browser, four
  across at 1024x600 makes tiles 220 px wide and breaks names inside words
  ("Jellyfi n", "YouTu be"); three across gives 298 px and breaks none. A
  panel now takes `columns:` under `advanced:`, overriding `launcher:
  columns:` for that screen only.

## 4.16.0

- **One arrow, one move, inside every link.** Reported from panels using the
  project: up, down, left and right need several presses each inside a link,
  "compared to YouTube which is very fluid". Measured on the shipped browser
  against a grid of links with no key handler of its own, taller than the
  panel: **three presses per row**, and one sideways where nothing has to
  scroll. That is Chromium's own spatial navigation, which scrolls a row into
  view before it will focus it -- YouTube's television interface never shows
  it because it moves its own focus and never falls through to the browser.

  The sender now carries its own fallback: one press, one move, with the
  chosen thing scrolled into view. It is **one press per row** on the same
  fixture.

  It stands aside wherever the page navigates for itself, through two gates:
  an arrow the page swallows is never touched, and a page that moves the
  focus without swallowing is noticed on the next turn and left alone for the
  rest of its life. The launcher, YouTube `/tv` and Jellyfin in TV layout are
  unchanged, and a text field keeps its arrows for the caret.

## 4.15.1

- **The Back button of the iPhone's remote now brings a panel home.** Reported
  from a panel: inside any link there was no way back to the launcher, while
  the same thing worked from a paired controller and from the `Remote home`
  button in Home Assistant.

  The way home was mapped onto HomeKit's `Exit` key -- which is in HomeKit's
  own table and **on no button of the Control Centre remote**. That widget
  gives a television exactly five: the pad, Select, Back, Play/Pause and ⓘ.
  So the one action a panel cannot do without sat where nobody could press it.

  Back goes home now, and Escape moves to the ⓘ button. It is the opposite
  split from a Bluetooth remote, deliberately: that one has both a Back and a
  Menu, and this one does not. Escape can afford the obscure button because
  it does nothing on nearly every page a panel shows.

## 4.15.0

- **The iPhone's own remote drives a panel now.** Turn on `homekit` under
  *Defaults*, restart, and each panel appears as a television in the Home app
  and in the remote widget of the iPhone's Control Centre -- the one built for
  an Apple TV. The pad moves between the launcher's tiles, its centre opens
  one, Back is Escape and the TV button brings the panel home.

  Pairing is the Home app's own: the add-on's log prints a QR code to point a
  camera at, and a code to type if you would rather. Unpairing is removing the
  accessory. Nothing is paired to the panel itself and no Bluetooth is
  involved -- the press arrives at the add-on, where the page is rendered.

  It replaces a recipe that was three things to configure: a `universal`
  media player pretending to be a television, a HomeKit bridge in accessory
  mode, and an automation to carry each key across. That is a mechanism to
  operate rather than a thing that exists, which is not what anybody asked
  for.

- **This add-on now runs on the house's own network.** A HomeKit accessory is
  found over mDNS, which does not reach the LAN from the Supervisor's private
  network, and the iPhone has to reach its port directly -- the same reason
  Home Assistant's own HomeKit works that way. The launcher still binds to
  `127.0.0.1` only and is reachable from nowhere else; the one consequence is
  that **port 8099 must be free** on the Home Assistant machine.

## 4.14.0

- **Every site's own press effect works now, not just the launcher's.**
  Reported from a panel as "jellyfin fait pareil que netflix le button ne
  dispose aucun effect" -- and naming those two and not Home Assistant is the
  whole diagnosis. The sender held a tap back until the finger lifted and then
  sent the press and the release together, so `:active` -- which is tied to
  the button really being down -- lasted about as long as one task. Measured
  through a real screencast: a button styled with `:active` alone, which is
  what Jellyfin and Netflix use, appeared pressed in **0 of 1** frames; one
  that animates its own feedback, which is what Home Assistant's Material
  buttons do, appeared in 15 of 25 either way. That is why only two of the
  four were reported.

  A tap now holds the button down for 80 ms, which is what a finger does
  anyway, so the page paints its own pressed state and a frame can contain it.
  The panel shows the press at the moment it used to show nothing, and the
  page acts 80 ms later -- which is the right way round, because what makes an
  interface feel quick is the first acknowledgement rather than the
  completion. `--press-hold 0` on a hand run restores the old behaviour.

## 4.13.0

- **A link tile now looks pressed when you press it.** Reported from a panel
  as the tiles having no effect "comme un button lvgl". The rule was already
  there and was already being applied -- and it lasted a measured median of
  **2.3 ms**, because the sender holds a contact back until the finger lifts
  and then sends the press and the release together. A frame at 25 pictures a
  second is 40 ms, so the pressed look filled 6% of one frame and was almost
  never photographed. It is held for 200 ms now -- about six frames at the
  rate a panel runs at just after a touch -- and made readable across a room.
  The OK button of a remote flashes the chosen tile too.

- **`stats` is off by default, and it should always have been.** It sat under
  a comment reading "all off" and shipped as on, printing one line every five
  seconds per panel: 17 280 lines a day for one panel, which buries everything
  else in the log. **An existing install keeps what it has** -- the Supervisor
  writes these defaults only when the add-on is first installed -- so turn
  `stats` off under **debug** in the add-on's configuration if you have been
  running it.

## 4.12.0

- **A remote or a gamepad now moves between links on sites that do not
  handle the arrows themselves.** Reported from a panel driving an NVIDIA
  Shield: YouTube fine, and Netflix, Orange TV and Jellyfin where "sometimes
  up and down work, with difficulty". That is not the remote or the dongle --
  a browser does not move focus with the arrows, only Tab does, so on a site
  with no spatial navigation of its own they fell through to the browser and
  SCROLLED the page. Up and down had somewhere to go and left and right had
  nothing, which is the report word for word. The browser is launched with
  spatial navigation on now. A page that handles its own arrows still wins --
  measured -- so the launcher, YouTube's television interface and Jellyfin in
  TV layout are unchanged.

## 4.11.1

- **A panel with `keep_profile` off now says what its old profile is costing.**
  Turning the option off leaves the folder where it is -- deliberately, so
  turning it back on finds what you were signed into -- but nothing opens it
  again, so somebody who switched it off to save space would have watched a
  gigabyte not move with no way to learn why. The log names it and says both
  ways out.

## 4.11.0

- **The profile of a panel you removed is removed too.** Reported from a real
  add-on whose `/data` had reached **2.1 GB**: three browser profiles on
  disk, of which one belonged to the only panel still configured. Nothing had
  ever removed one, so a panel renamed or taken out of the list left a whole
  browser's home behind for good. The panels you have configured keep theirs;
  everything else under `/data/profiles` goes at startup, and the log says
  what went and how much it freed.

  Nothing is swept when no panels are configured -- a configuration that
  failed to load must never be read as a house with no panels -- and turning
  `keep_profile` off does not hand that panel's folder to the sweep.

- **A panel's browser no longer fills the disk with cache.** Chromium sizes
  its own cache from the free space it can see, which inside an add-on is the
  whole host disk, so the one panel still configured above held **1.2 GB** on
  its own with a single cache entry of 76 MB in it. It is capped at 150 MB
  now, and the number was measured rather than picked. The same setting
  governs the compiled-code cache, and your add-on's four biggest entries
  there were 13.4 MB each -- Home Assistant's own bundle, on the page a panel
  shows all day. At 150 MB that is still cached, to the byte; at 60 it is
  refused outright. So the cap costs nothing and a tidier-looking number
  would have made every page load slower.

  Chrome's machine-learning accessories are turned off with it. They download
  a model and keep it in the profile -- 46 MB of it in every profile above --
  for a browser whose whole job is to paint a dashboard.

- **The log says what each profile costs**, at startup, so nobody has to open
  a shell inside the container to find out. A figure that keeps climbing past
  a few hundred megabytes is now a bug rather than a panel that has been
  running a long time.

## 4.10.1

- **An arrow at the edge of the tile grid no longer scrolls the page away.**
  Reported from a panel as up causing trouble, and the Bluetooth log showed
  the press being decoded perfectly -- because the fault was here. The
  launcher swallowed an arrow only when it FOUND a tile in that direction, so
  up on the top row (and down on the bottom, and left on the first column)
  fell through to the browser, which scrolls. From the glass that is the
  launcher jumping away from the tile you had just chosen, and the focus ring
  ending up somewhere you cannot see. The arrows belong to the grid on this
  page; there is nothing else on it to scroll to.

- **The first arrow now chooses by direction**: down or right reaches for the
  first tile, up or left for the last, the way a menu does. It always took
  the first before, so up and down did the same thing from a cold page.

## 4.10.0

- **A remote or a gamepad can drive the links.** The tiles are plain
  `<a href>`, and in a browser the arrow keys do not move the focus between
  links -- only Tab does. So a panel could pair a remote, carry its presses
  across the socket and replay them perfectly into the page, and still sit
  there. The launcher listens for the arrows now and moves between tiles
  geometrically: down means the tile below, not the next one in the markup.

  The chosen tile shows a ring in the accent colour, because a panel driven by
  arrows has nothing else to say where it is -- no pointer, no hover. It is not
  animated: a ring that pulses is a repaint, and a repaint is a rectangle on
  the wire for as long as the panel is awake. Nothing is focused when the page
  loads, so a panel nobody drives with a remote sends exactly what it sent
  before; the first arrow chooses rather than moves.

- **`portall.home` is back**, one release after it was removed -- and putting
  it back needed no change to any sender at all. 4.9.0 kept the sender's half
  of the `'H'` message deliberately, on the grounds that a board is flashed by
  hand while the sender is fetched when this image is built, so the two are
  never updated together and the tolerant end is the one to keep. A remote with
  a Back button is what wanted it, and that patience is what paid.

- **`portall.key`** is the new half: it replays one key into the browser
  rendering the page. What crosses the wire is the HID usage the device itself
  reported, and this sender turns it into the browser's own name for that key
  -- one table, here, correctable by rebuilding this image rather than by
  reflashing every panel in the house.

## 4.9.0

- **`portall.home` is removed.** It was added so the way back could be
  something other than a finger, and nobody was calling it: the corner gesture
  is how a panel comes home. A message type nothing sends is a thing to keep
  in step for no one.

  Gone from the component, the header and the wire. **The sender still
  understands the message**, deliberately -- a board is flashed by hand and the
  sender is fetched when the add-on's image is built, so the two are never
  updated together and the tolerant end is the one to keep.

- **`portall.sleep` and `portall.wake` stay, and the pair is the point.** They
  are the only thing on the board that reaches the SENDER: nothing else calls
  `set_awake`, no touch wakes it, and ESPHome cannot do it natively because
  the sender is a process on the Home Assistant server rather than anything on
  the panel. Turning the backlight off without `portall.sleep` leaves the
  server rendering and transmitting a dashboard into the dark; `portall.wake`
  is what starts it again. Using neither is a perfectly good choice -- it just
  costs that traffic.

## 4.8.0

- **Reolink and Immich are drawn at the right size now**, reported as too
  small beside the other logos. Two different causes.

  **Immich carried a transparent margin**: 25% of its picture was nothing at
  all, so 33 px of its 43 were drawn where a simple-icons glyph fills all 43.
  That margin is cropped off before it is embedded, and it measures 42x42
  against Jellyfin's 43x42 -- the same.

  **Reolink is a badge**, a white R on its own blue rounded square, and the
  square is not the mark. Drawn at the size a bare glyph wants, the letter
  inside it was 23 px against a glyph's 43. A badge brings its own ground, so
  it now takes the whole icon square the way an app icon does everywhere
  else, and the R reads at 39.

  Which of the two a picture is comes from its own alpha rather than a
  judgement: 95% opaque is a badge, 57% is a glyph with the background cut
  away.

## 4.7.0

- **Immich draws its five colours again.** Reported from a panel as white
  instead of coloured, and 4.5.0 is what did it: the mark came from
  simple-icons, whose tracings are a single colour, and that blue measured
  **2.46:1** against a dark card -- below the 3:1 the new contrast rule asks
  for, so it was drawn in the theme's ink.

  The rule is right and 2.46:1 really is too faint. What was wrong is asking a
  five-colour logo to be one colour at all, so `immich` is now carried as Home
  Assistant's own icon for that integration, like `reolink`. Measured on the
  rendered page, both themes: red, orange, green, blue and pink, five distinct
  colours, identical on dark and light.

  If another logo comes out flat and its real one is not, say so -- anything
  Home Assistant has an integration for can have the same treatment.

## 4.6.0

- **`reolink` draws the real Reolink logo.** simple-icons, where the other 50
  marks come from, carries 3460 brands and Reolink is not one of them -- so
  there was no public-domain tracing to embed and the name gave a camera emoji.

  Home Assistant keeps a square icon for every integration it supports, in its
  own `home-assistant/brands` repository, and that is the right source for an
  add-on: same project, same nominative use, and the icon a household already
  sees beside that integration. It is carried here rather than fetched, like
  every other picture on the launcher, and it is not recoloured -- it brings
  its own blue ground.

  Measured on the rendered page, both themes: the image loads at 256x256,
  draws at 43x43 on the tile, and reads Reolink's blue.

## 4.5.0

- **The YouTube logo was a white badge on a dark panel.** Its red is `#FF0000`,
  whose relative luminance is 0.213 against a threshold of 0.22 -- so the rule
  meant to rescue near-black marks swapped it for the near-white ink, and the
  play badge came out white. Netflix cleared the same threshold by 0.002, which
  was luck rather than a design.

  The measure was wrong: what decides whether a mark can be made out is its
  **contrast against the tile**, not how bright it is on its own, and those two
  part company exactly at a saturated red. Against the real dark card, that red
  is **4.31:1** -- comfortable. The rule is now WCAG's 3:1 for a non-text
  graphic, computed with the gamma properly undone.

- **And the light-theme half of that rule had never done anything at all.** It
  fired only above 0.82, which is near-white, and no brand in the collection is
  near-white -- so on a light theme it replaced **nothing of fifty**, while
  Spotify sat at 1.92:1, Plex at 1.97 and Jellyfin at 2.86, all washed out.
  Sixteen marks are legible there now.

  Measured on the rendered page, both themes: YouTube `rgb(255,0,0)` on dark
  where it was `rgb(232,236,244)`, GitHub still the ink, Spotify and Jellyfin
  keeping their colours on dark and taking the ink on light.

- **`reolink` gives a camera** rather than nothing, along with `hikvision`,
  `dahua`, `tapo`, `annke`, `amcrest` and `foscam`. None of them is in
  simple-icons -- checked against all 3460 marks it carries -- so there is no
  public-domain tracing to embed, and a name is the honest answer. The same
  call Prime Video already had.

## 4.4.0

**`home_taps` is gone.** It was added two releases ago, and counting taps
costs the corner in a way no setting can undo: the first of two taps cannot
be acted on until the window for the second has passed, so a tap there is
either late or swallowed. A page may have its own control under that corner
-- Jellyfin's player puts its Back arrow exactly on it -- so the way home is
the hold and the sideways swipe again, as it was before.

If you had set it, the Supervisor drops the key and says so once. Nothing
else to do.

- **A quick tap in the top-left corner reaches the page**, with no delay.
  Under 350 ms is a tap and goes straight through.

- **A press longer than that still reaches nothing.** It was somebody
  attempting the hold and letting go early, and delivering it is what used to
  land on Home Assistant's sidebar button and repaint the whole screen at
  410 KiB/s. The mark lights up instead.

- The startup line says so rather than printing a number:
  `hold 1s, a tap under 0.35s reaches the page`.

Seven cases measured on a panel's own geometry.

## 4.3.0

- `home_taps` defaulted to `0`, so a new install got the hold and the swipe.
  4.4.0 removes the setting outright, for the reason above.

## 4.2.0

- **A tap in the top-left corner reaches the page again.** Jellyfin's player
  puts its Back arrow exactly where the home corner is, and a panel watching a
  film could not leave it -- every tap there was swallowed. So was anything
  else a page puts in that corner.

  A single tap is now held back for 450 ms and then delivered where it landed:
  the cost of a double tap everywhere it exists, since the first of two cannot
  be acted on until the window for the second has passed. Two taps still go
  home and the page is told nothing at all.

  A press **longer** than 350 ms in the corner still reaches nothing, and that
  half stays: it was somebody attempting the hold and letting go early, and
  delivering it is what used to open Home Assistant's sidebar on every failed
  attempt. Quick tap through, slow press swallowed.

  Nine cases measured against a panel's own geometry, and the fault reproduced
  against 4.1.0 first: the quick corner tap pressed the page **0 times** there
  and once here, a corner tap followed by a tap elsewhere lost one of the two,
  and the swipe, the diagonal drag and the downward drag are unchanged.

## 4.1.0

- **The launcher's weather works without a token.** It read Home Assistant
  through the house's long-lived token, so it depended on *where* that token
  had been put -- and 3.0.0 moved tokens onto the links, so filling in a
  panel's `token:` instead left the weather with no address to read from. An
  add-on does not need any of that: the Supervisor gives it a credential of its
  own and proxies `/core/api/...` to Home Assistant with it. `entity:` is now
  the whole setting, and nothing else about your configuration matters to it.

  This needs `homeassistant_api: true`, which is new in this version -- so the
  weather starts working on the update and not before.

- **The failure line could not tell the truth.** With no token on a link it
  said "there is no url: to read it from" while a url sat right there. It can
  only appear at all outside a Home Assistant add-on now, where it names both
  halves at once.

- **The form says which of the two tokens to fill in.** The link's is the one
  that matters -- a token belongs to an address, and a link is the only thing
  here that names one. A panel's `token:` is an override, for the rare panel
  that opens a *different* Home Assistant, and both the form and the
  documentation now say so where somebody filling one in will read it.

## 4.0.0

**Read the migration below before updating.**

- **The form is grouped.** Thirty settings sat at the root, nineteen of them
  describing the launcher's appearance, and `panels:` -- the one thing that has
  to be filled in for anything to appear -- was the last of them. They are
  behind five headings now: **panels**, **links**, **launcher**, **defaults**,
  **debug**. A panel goes from twenty-three fields to six, with the three
  calibration values together under `touch:` and everything that has a default
  under `advanced:`.

  **Nothing was removed and nothing changed its meaning.** Proved rather than
  asserted: the grouped defaults, put back flat, are the old defaults key for
  key with no value changed; the sender's command line is identical; and the
  launcher page rendered from each is byte for byte the same 8030 bytes.

  One function does the ungrouping, so the regroup cost that function rather
  than every reader of every setting -- `launcher.py` and `ha_send.py` are
  untouched.

- **Migration, and it is manual for a reason.** The Supervisor drops a key the
  schema no longer knows *before* `run.py` ever sees it, so no code inside the
  add-on can carry a 3.x configuration across. Open the add-on's options, use
  the three-dot **Edit in YAML**, copy the lot, and run it through
  `tools/convert4.py` in this repository -- or paste it where you got this
  add-on from and ask. The converter also names the settings that are gone
  rather than dropping them in silence.

- **`home_corner` and `home_hold` are gone**, as of 3.7.1. The corner is 14% of
  each axis and the hold is one second; two taps in that corner need neither.

- **And the check that catches this class of fault was itself broken by the
  change.** `checkaddon.py` walked only dictionaries, so with `panels:` spelled
  as a list it examined eight of twenty-seven settings and passed -- a panel's
  whole `advanced:` group, the newest part of the form, never looked at once.
  It walks lists now, resolves a renamed flag out of `run.py`'s own table, and
  runs each probe through the real loader rather than through `command_for()`
  alone, so the group in the middle is exercised too. Both faults were
  reproduced against it before it was believed.

## 3.8.0

- **A `debug:` group, to find out whether this form can be grouped at all.**
  The options are thirty keys deep at the root, nineteen of them describing the
  launcher's appearance, and `panels:` -- the one thing anybody must fill in --
  is the last of them. Folding related settings behind one heading is the
  obvious answer, and `links:` and `panels:` already prove the Supervisor folds
  a list of objects. Whether it folds a plain dictionary the same way has never
  been seen here, and moving keys is the one step that cannot be undone.

  So this release moves nothing. `debug:` carries `stats`, `show_media` and
  `show_touches` **alongside** the three flat keys, which stay exactly where
  they are. Tick either and the diagnostic turns on; a Supervisor that will not
  fold the group costs nothing at all.

  What to look at: open the add-on's options and see whether `debug` appears as
  a heading with three switches under it, or as something unusable. That
  answers it, and the full regroup -- five headings instead of thirty keys --
  follows or does not.

## 3.7.1

- **`home_corner` and `home_hold` come off the form.** They were added because
  a three-second hold in a small corner was barely reachable, and they were the
  right answer to that. Two taps need neither: a corner is far easier to hit
  twice than to stand still in, so the default 14% and 1s are simply right and
  nobody has to read past two settings to find that out.

  The behaviours stay exactly where they were -- the hold still works at one
  second, the corner is still 14% of each axis. Only the knobs are gone, and
  the Supervisor drops a key it no longer knows with a warning rather than a
  failure. A panel carrying `home_corner: 25` goes back to 14, which is 179x112
  page pixels and ample for a tap.

## 3.7.0

- **Two taps in the corner bring the panel home.** About 300 ms against one to
  three seconds of holding perfectly still, and it is the same corner with the
  same mark, so there is nothing new to find. `home_taps: 2` by default; `1`
  makes a single tap do it and `0` leaves only the hold and the sideways swipe.

  It is 3.5.0 that made this possible: once a press in the corner stopped
  reaching the page, the corner was free to count presses. Before that, every
  tap of a double tap would have pressed whatever sits underneath -- on a Home
  Assistant dashboard, the sidebar button.

  Driven against a stub browser on a panel's own geometry over nine cases: two
  taps 0.2s apart go home and 0.9s apart do not; one tap does not; a tap
  elsewhere between two corner taps resets the count; an ordinary double tap
  away from the corner still clicks the page twice; the hold and the swipe are
  untouched; and `1` and `0` behave as they say.
- The startup line and the return line name which of the four ways asked --
  `held 1.0s`, `tapped`, `swiped`, or `asked by the board`.

## 3.6.0

- **The way back is no longer only a finger: `portall.home`.** Until now the
  gesture lived entirely in the sender, which is what made it work at all -- a
  panel has no Back button and a site playing full screen swallows whatever
  the page is given, so the corner has to be decided by arithmetic before the
  page sees the contact. The cost of that was that only a finger could ever
  ask.

  The board can ask now, so anything in its YAML can: a physical button, a
  Home Assistant automation, a presence sensor releasing, a voice command.
  It sits beside `portall.sleep` and `portall.wake`, which already go the same
  way, and like them it only TELLS the sender -- nothing on the board changes.

  ```yaml
  button:
    - platform: template
      name: "Retour a l'accueil"
      on_press:
        - portall.home: udisp
  ```

  Needs the component from this repository's `main` on the panel as well as
  this add-on: the board is what sends the new message.

## 3.5.1

- **The return now reports one figure, which is what a stopwatch gives.**
  The log offered its parts -- hold, opening, picture, socket -- and never
  their sum, so comparing it with what somebody counts on the glass took
  arithmetic. It now ends with `Home: 1.4s from the finger landing to the
  picture leaving for the panel (hold 1.0s as asked, then 0.4s)`.

  Everything in that figure happens on the machine doing the rendering. If
  the screen takes longer, the difference is the board, and no setting here
  shortens it.

  Simulated across the gesture at 0.5, 1, 2 and 3 seconds and at loop rates
  from 110 Hz down to 10 Hz, with and without a finger that shifts while it
  holds: the trigger lands within 11 ms of what was asked in every case, so
  `home_hold: 1` and `home_hold: 3` differ by exactly the two seconds
  between them.

## 3.5.0

- **A press in the corner no longer reaches the page.** This is what the
  "coming home takes five seconds" reports were actually made of, and it took
  a timestamped log to see: there was never one slow gesture, there were
  *two* gestures. A first attempt lasting 0.13s was too short to go home, so
  it was delivered as an ordinary press -- and the corner covers Home
  Assistant's sidebar button, which opened and repainted the whole screen
  (410 KiB/s in the window after it). A second, proper hold then followed.
  First finger to picture on the wire: 4.67s, of which the gesture itself was
  3.4s.

  The corner belongs to the way back now. A press that lands in it is never
  passed on, however short.

- **And a swallowed press lights the mark again**, rather than doing nothing
  and saying nothing -- which is what made somebody try again, and trying
  again is where the seconds went.

- Only a press that would have been a *tap* is swallowed: a drag out of the
  corner is a scroll and is untouched, a sideways swipe still goes home, and
  a press anywhere else is unaffected. Checked over all six.

## 3.4.1

- **The return is now timed all the way to the socket.** `offer()` hands a
  picture to a thread and returns at once, so `first picture 0.0s` meant
  *given to the writer*, not *gone*. A panel's log showed 3.4s from finger to
  that line while the screen was reported as taking over five, and the gap
  had to be either the writing or the board -- with no way to tell which. The
  log now says when the picture finished going down the socket, and says
  outright that anything later than that is the board rather than the
  machine rendering.
- **One reading of the clock per timestamp.** `strftime` and `time()` were
  read separately, so at a second boundary they disagreed -- a real log
  carried `19:27:30.9` followed by `19:27:30.0` on a *later* line. The corner
  lines carry milliseconds now too, since that is the resolution they are
  read at.

## 3.4.0

- **Coming home sent the page you were leaving, first.** Reported as three
  seconds of hold taking more than five to arrive, and the log could not show
  it because the log was measuring the wrong picture.

  At a navigation the sender clears what it diffs against, which makes the
  next turn want to send whether or not the browser has painted anything new
  -- and the last decoded frame is still the page being left. So the panel
  received a full redraw of the dashboard, 130 KiB of it, and only then the
  launcher, once Chromium had painted and encoded the new page. From the
  glass that is a return that drags; from the log it read `first picture
  0.0s`, which was true and about the wrong picture.

  The frame in hand is now dropped along with the comparison. Nothing is sent
  until the new page has actually painted, and the timing line says `first
  picture of the new page`, which is the figure that was wanted all along.
- **Waking a parked panel had the same fault**, in the same shape: it woke on
  the page it had before it slept and changed to the real one a moment later.

## 3.3.4

- **The log claimed a successful hold had been abandoned.** A hold that has
  gone home leaves its clock in place -- only the "already spent" flag is
  set -- so the finger lifting half a second later printed *the hold is
  abandoned* about a gesture that had just worked. A diagnostic that accuses
  a working gesture of failing is worse than no diagnostic at all, and this
  one was a day old.
- **And the success now says so where it happens**, with the thing nobody can
  know from the glass: `hold complete after 3.00s -- going home. Keeping the
  finger down past this point changes nothing`. A panel measured 3.94s of
  finger for a 3s hold, because there is no way to feel the moment it fires.

## 3.3.3

- **Every line in this log now carries the time it happened at.** The
  supervisor does not stamp an add-on's output, so three lines in a row could
  be a second or a minute apart -- which is the entire question whenever
  something is "too slow".
- **`show_touches` is now a setting**, and the corner gesture says what it
  makes of each contact. A hold can be lost three ways and all three used to
  be the same silence: the finger drifts out of the corner, the finger lifts
  early, or it never landed in the corner at all. Each says so now, with how
  far the hold had got:

  ```
  17:06:37.4 [salon] corner: landed at (0,0), inside 179x112 -- holding for 3s
  17:06:38.6 [salon] corner: left at (0,199) after 1.20s of 3s -- the hold is
                     lost and does not restart until the finger lifts
  ```

  Noisy by design and off by default -- turn it on only while diagnosing.

## 3.3.2

- **Coming home now costs what you set it to, and no more.** With
  `home_hold: 3` a panel measured 3.0 s of hold, 0.8 s of opening and 0.0 s
  to the first picture -- and that last figure is what settles it: the
  picture was ready the moment the wait ended, so most of the 0.8 s was
  allowance for a page that had already arrived. The launcher is served from
  localhost by the add-on itself, so its settle is **300 ms** now. A panel
  showing Home Assistant keeps its three seconds, and an ordinary site keeps
  its 800 ms; they paint in stages and this one does not.
- One function decides that wait and the startup line reads from it, so what
  the log says and what the sender does cannot drift apart.

## 3.3.1

- **Coming home is now timed out loud, in its three separate pieces.**
  Reported as more than seven seconds with `home_hold: 3`, and three rounds
  of this were spent guessing because nothing in the log could say where the
  time went. The gesture side is accurate -- measured, a 3.0 s hold fires at
  3.02 s -- so the rest is elsewhere, and now it says so:

  ```
  Home: corner 14% (179x112 of the page), hold 3s, settle 800ms
  Home: back to http://127.0.0.1:8099/ -- held 3.1s, opened in 0.9s
  Home: first picture 0.3s after the page opened
  ```

  The hold is the gesture, the open is the navigation plus the settle, and
  the picture is the panel. A single total tells you none of the three.
- The startup line also names the corner and the hold **actually in force**,
  so a setting that never reached the sender stops looking like a setting
  that reached it and did something unexpected.

## 3.3.0

- **The corner that brings a panel home is now yours to size and to time.**
  `home_corner` is how big it is, as a percentage of each axis (14 by
  default, so a 179x112 corner on a 1280x800 page); `home_hold` is how long a
  finger must stay in it (1.0 s by default). Both are per panel. The mark
  drawn in the corner follows `home_corner`, so what is pressed and what is
  seen cannot drift apart, and short of the hold the tap still reaches the
  page -- the corner stays usable for whatever is under it.
- **And coming home stopped costing three seconds it had no use for.**
  Reported as three to five seconds to get back to the launcher. Only one of
  those was the hold. The rest was the settle written for Home Assistant,
  which paints in stages -- shell, then cards, then their data -- and which a
  panel on the launcher was paying too: with no token there was no dashboard
  address to compare against, so the page stayed *unknown* rather than
  *not Home Assistant*, and unknown takes the long wait. The add-on knows
  perfectly well when it has pointed a panel at its own launcher, and says so
  now. Measured: **3000 ms before, 800 ms after**, with a panel showing a real
  dashboard untouched at 3000.

## 3.2.1

- **A video wallpaper that will not play now says so.** Reported as an .mp4
  that never started. It is not the configuration: H.264 is patented and the
  browser this add-on downloads does not carry it -- measured on the shipped
  build, `canPlayType` for `avc1.42E01E` answers nothing while VP9, VP8 and
  AV1 all answer *probably*. A `<video>` that cannot decode its file paints
  **nothing**, which is the blank rectangle nobody can diagnose from a panel.
  The page now reports the failure to the add-on and the log names the cause
  and the two ways out, once rather than on every visit.
- The documentation says it too, with the one-line conversion to WebM.

## 3.2.0

- **The weather on the launcher was frozen at whatever the add-on had started
  with.** Reported as 16 degrees on a panel against 30 on the dashboard, and
  as taking ten minutes to catch up -- which is exactly what it was. Two
  faults, both on the page:
  - the script scheduled its first reading for **ten minutes after the page
    loaded** instead of reading at once, so nothing could correct the number
    before then;
  - and the page itself was built **once, at startup**, so the number in it
    never moved however often the add-on re-read the house.

  Measured against a stand-in Home Assistant, the shipped 3.1.0 beside this
  one: 3.1.0 makes **0** requests for the reading at load and still shows
  `16°C` after the panel comes home; this makes one per load and shows
  `30°C`. The page also asks every two minutes now rather than every ten --
  that fetch never leaves the machine, and writing the same text paints
  nothing, so an unchanged reading is not a rectangle on the wire.
- **`blank_after` is off the top of the form.** It is not the timer that turns
  a screen off -- that is the board's own YAML -- it is what the SERVER does a
  while after the panel has gone dark: let the page go, so a machine that is
  on anyway stops spending a second of CPU every ten on a screen nobody is
  looking at. It keeps its 300 seconds, and stays available on a panel's own
  entry for anyone who wants another number or `0`.

## 3.1.0

- **`launcher_slideshow_urls`** -- the photograph frame, for pictures that are
  already on a server. A NAS, an Immich, anything serving a folder over HTTP:
  give the addresses, one per entry, instead of a folder this add-on can read.
  The panel's own browser fetches them. Given both, the list wins.
- **Uploading photographs needs nothing from this add-on**, and the
  documentation now says where: Home Assistant's Media panel (Media > My media
  > Upload) writes into `/media`, which is already mounted here. Point
  `launcher_background` at that folder.
- **A GIF given by address can be frozen now.** Holding one on its first frame
  means reading its pixels back out of a canvas, which a browser refuses for a
  picture fetched from anywhere else -- so with `launcher_background_motion`
  off it went on looping. The add-on copies that one file here once, where the
  page can freeze it, and says so in the log. A video never needed this:
  pausing one asks the browser for nothing.
- Measured on the pixels, on a server serving pictures at addresses with no
  extension in the path, which is the shape a photo server really produces:
  three cycling and wrapping, the first one held with the slideshow off, an
  address that is not one ignored with a line saying why, and a GIF and a
  video by address each still and moving on either side of the switch.

## 3.0.0

**Read "Moving from 2.x" in the documentation before updating.** Two settings
left the top of the options page, and an update that finds them missing shows
a panel a login screen rather than a dashboard.

- **Home Assistant is a link now.** `token` and `url` are gone from the top of
  the form; the dashboard's address and its token go on the **Home Assistant
  link**, beside `quality:`, `fps:` and `user_agent:` which already lived
  there. Asked for in those words after somebody testing this could not see
  why a token sat above a list of links, and they were right: a token belongs
  to an address, and the list already had one per link.
- **Copy your token out before you update** -- it is not shown anywhere else
  once the field is gone -- and give **every panel a `url:` of its own**
  (`launcher`, or the page it shows). The url used to be inheritable from the
  top and there is nothing at the top to inherit any more. The log names any
  panel that is missing one.
- The token is written into the storage of **that address and nowhere else**,
  which is what lets one panel carry the house's dashboard alongside YouTube,
  Jellyfin and anything else without any of them seeing it. Measured across
  three origins in a browser: each gets its own token, a repeat of the same
  address is ignored, and a third origin gets nothing at all.
- `home_assistant: false` on a panel now withholds the links' tokens as well
  as its own, which is what that switch always meant.
- `port`, `fps` and `quality` **stay** at the top. They are the panel's, not
  the link's -- and `fps` and `quality` already exist per link as overrides.

## 2.6.0

- **Five settings are gone from the form**, because they only filled it:
  `launcher_title`, `launcher_subtitle`, `launcher_color`, `user_agent` and
  `import_profile`. A launcher whose every tile is labelled does not need the
  word "Panel" over it, so with no title there is now no heading at all.
  `user_agent` and `import_profile` are **not** removed as features -- they
  stay on a panel's own entry, and `user_agent` on a link, which is where they
  always belonged: a panel told to say it is a television was saying it to
  Home Assistant as well.
- **The date sits under the time, and carries the year.**
- **White and black** join the palette names for `launcher_clock_color` and
  `launcher_date_color`. Neither is a Tailwind palette, and both are what
  somebody actually wants over a photograph.
- **A digital photograph frame.** `launcher_background` now takes a FOLDER as
  well as a file or an address; `launcher_slideshow` cycles through it, with
  `launcher_slideshow_seconds`, `launcher_slideshow_fade` and
  `launcher_slideshow_rescan` -- the last so a photograph dropped in appears
  without a restart. Off, a folder shows its first picture.
- **A GIF or an MP4 wallpaper can move**, behind `launcher_background_motion`,
  off by default. Off, a video shows its first frame and a GIF is frozen on
  its own -- the picture is there and costs nothing.
- **What the moving wallpapers cost, in one line, because it is the only thing
  here that is never free:** a picture that changes is a whole panel on the
  wire, about 130 KiB at 800x1280. A hard cut costs one; each second of fade
  costs about `fps` of them; a playing video costs that for ever.

## 2.5.0

- **`launcher_css` is gone.** It was offered first, on the argument that one
  general mechanism beats a setting per thing -- and that argument is the
  maintainer's convenience, not the household's. Nobody should have to write a
  stylesheet to make the date bigger. Homepage was read rather than remembered
  before this was rewritten: it names the size of each widget from a fixed
  list and has no CSS field at all, which is the shape followed here.
- **The date has its own size and its own colour**, beside the clock's:
  `launcher_date_size` and `launcher_date_color`.
- **The colours are lists now, not a typed-in name.** `launcher_clock_color`
  and `launcher_date_color` offer the same palette names as `launcher_color`,
  with **`theme`** for the theme's own text colour. If the update reports an
  invalid configuration -- 2.4.4 stored an empty value here, which is no longer
  one of the choices -- set both to `theme` and save.
- The sizes keep the words they had: small, medium, large, huge. Homepage's own
  scale runs `xs` to `4xl`, and "large" is what somebody filling in a form at
  eight in the evening reads faster.
- The weather has no colour of its own on purpose: it is an emoji, which the
  browser draws in its own colours whatever it was told.

## 2.4.4

- **The clock, the date and the weather get plain settings**, which is what was
  asked for and what should have been offered first:
  `launcher_clock_size` and `launcher_weather_size` (small, medium, large,
  huge), `launcher_align` (left, center, right) and `launcher_clock_color`
  (a palette name, the same list as `launcher_color`).
  The sizes are named rather than in pixels because *large* is a decision and
  *72px* is an experiment, and each is still a range so it adapts between panel
  shapes. Measured at 1280x800: 40px at `small` through **130px** at `huge`.
- `launcher_css` stays, and stays **last**, so it still overrides these for
  anything they cannot say.

## 2.4.3

- **`launcher_css`** -- your own styling for the launcher, last in the page's
  stylesheet so it wins. This is where the clock's size, its place and its
  colour live, and the date's and the weather's and the tiles' too. One option
  rather than a setting per thing: the next ask would have been the date, then
  the weather, then the cards, and a form nobody can read is a form where the
  setting that matters gets missed. The documentation lists the selectors and
  carries lines to copy.
- It can only ever look wrong: a stylesheet runs nothing, an unknown rule is
  skipped, and anything resembling the end of the element is neutralised --
  verified against a deliberate attempt to close the tag and write markup
  after it.

## 2.4.2

- **The weather now appears.** It asked Home Assistant at the shared `url:` as
  it stands -- and that is nearly always a dashboard, so it was requesting
  `http://homeassistant:8123/lovelace/0/api/states/weather.home`, a 404 every
  time. It takes the origin now. Reported as the weather never showing while
  the clock beside it worked.
- The failure line names **the address it tried**, which is what would have
  made the above obvious in one look instead of none. And an entity that was
  asked for but cannot be read for a structural reason -- no `url:`, no
  `token:` -- now says so rather than staying silent.

## 2.4.1

- **Silence is no longer sent to the panel**, which was costing **93.8 KiB/s**
  for ever on any panel with sound -- 48 kHz of 16-bit mono, streamed at a
  screen showing a page that was playing nothing. Found in a user's log the
  day after the counter that shows it arrived: `0.0 pictures/s, 0.0 KiB/s ...
  sound 50/s` on a still page, which contradicts the one thing this project
  advertises loudest -- that an idle panel costs nothing.
  Exactly-zero blocks are dropped, so a quiet passage one sample away from
  silence still goes out.

## 2.4.0

- **The launcher has a clock, a date and the weather**, above the links, as on
  Homepage. `launcher_clock` is on by default; `launcher_weather` takes a Home
  Assistant weather entity and is empty for none.
  - They are formatted by the browser, so they follow the panel's `locale`:
    `fr-FR` gives `19:00` and `mercredi 2 septembre` without this add-on
    knowing any French.
  - **No seconds**, deliberately: a digit changing every second is a rectangle
    sent to the panel every second for as long as it is awake. On the minute it
    is one small rectangle a minute.
  - The weather is read by the **add-on**, which already has the token and the
    address, and served to the page from 127.0.0.1 -- the page never reaches
    Home Assistant and never carries the token. Refreshed every ten minutes; a
    reading that cannot be had leaves the launcher with no weather and one line
    in the log.

- **The `DRM yes/no` field is gone, because it was wrong twice over.** It
  reported whether `navigator.requestMediaKeySystemAccess` exists, asked on
  `about:blank` -- where, measured, it does not exist for any browser, so the
  line said `no` always. And in a secure context, where it does exist, that
  says nothing about Widevine: the same browser answers `NotSupportedError`
  for `com.widevine.alpha`.
- In its place, one honest line on the first secure page a panel opens, asking
  for Widevine itself: **`Browser: no Widevine DRM, so Netflix, Prime Video,
  Disney+ and anything else that requires it will not play`**. Nothing is
  printed on an insecure page, where the question cannot be asked at all.

## 2.3.4

- `stats` now ends with **`sound N/s`** whenever there is sound, and `lost`
  when the link was too busy to take it. The capture runs at 48 kHz whatever
  `fps` is, in 20 ms blocks, so 50 a second is all of it arriving -- and
  "the audio breaks up" had no number to look at before this. The sound is
  **not** slowed by a link's `fps`: it is not tied to the picture rate at all,
  and a lower limit gives it more room rather than less.

## 2.3.3

- **A frame limit per link** (`fps:` beside `quality:`), and it is the setting
  that fixes a stuttering cast where lowering the quality did not. Measured on
  a panel: at quality 20 it saturated carrying **919 KiB/s with 42% waiting**,
  where the same panel had carried **1429 KiB/s at 1%** browsing a few minutes
  earlier. Fewer bytes, forty times the waiting -- so bytes are not what runs
  out. On full motion every picture is a whole panel, and a whole panel is a
  fixed cost the board pays each time whatever the JPEG weighs, so the number
  of them is the thing to lower. `fps: 15` on the YouTube link; the dashboard
  keeps the panel's own rate. A touch does not lift a capped link past its
  limit, or the stutter would return for two seconds on every brush of the
  glass.

## 2.3.2

- **The image is about 323 MB smaller.** `playwright install chromium` fetches
  two browsers -- the full Chromium (597 MB measured) and the headless shell
  (323 MB) -- and the sender stopped wanting the shell when it started
  preferring the full build: the shell is a cut-down one and looks like it to
  any site, which matters to anybody signing in from a panel. It was a fallback
  below a fallback, since a system browser is preferred above both. `--no-shell`
  drops it, and an older Playwright that has never heard of the flag still
  installs both.
- If no browser at all will start, the log now names each one that was looked
  for instead of leaving a bare "Executable doesn't exist".

## 2.3.1

- Pages are now told the panel **has a touchscreen**. It was reporting
  `navigator.maxTouchPoints: 0` on a device whose only input is a finger --
  harmless on a desktop page, a flat contradiction on one given a phone or
  tablet user agent, which some sites answer by serving the desktop layout
  anyway. Measured safe for the way contacts are replayed: a press still fires
  pointerdown, mousedown, mouseup and click, and scrolling is unchanged.
  Off with `no_touch`.
- **YouTube has one documented arrangement now, and it works completely**:
  `youtube.com/tv` with a smart-television `user_agent` on the link,
  `quality: 20`, signed in with a code typed on your phone, and the phone as
  the remote. Every other route is listed with the way it fails -- the
  pairing does not sign the ordinary site in, a phone or tablet string lands
  on that same site, and a Chromecast string gets the idle "ready to cast"
  screen. See **YouTube: television mode, and the phone as its remote**.
- `quality: 20` is the starting point there, and the arithmetic is why: full
  motion makes every picture a whole panel, so 800x1280 at quality 40 asks for
  1.8-2.5 MB/s from the radio. Video hides compression far better than a
  dashboard does.

## 2.3.0

- **A `user_agent` per link**, beside the `quality` per link, and for the same
  reason: a panel is not a television anywhere except on one tile. Setting it
  on the panel told Home Assistant and the launcher they were talking to a
  television too. It is applied to the **request** rather than afterwards,
  which is the only place it can work -- `youtube.com/tv` is a junction, not a
  page, and by the time the address could be read the redirect has happened.
- Use a **smart-television** string. A **Chromecast** one (`CrKey/...`) makes
  YouTube show its "ready to cast" screen and wait for a phone to send it
  something, which is not the television interface and has no sign-in code on
  it. The previous release recommended one; it was wrong.

## 2.2.1

- **`import_profile`** -- sign in on a machine with an ordinary browser, and
  hand the profile to a panel. This is the answer to Google refusing to sign a
  driven browser in, and it comes from the right observation: a Raspberry Pi
  with Chromium signs in fine, because a person is driving it. What Google
  checks is the signing in; afterwards the session is a cookie, and a cookie
  written by an ordinary browser works here -- measured end to end. See
  **Signing in somewhere else** in the documentation, and note the
  `--password-store=basic` step, which the copy fails silently without.

- The log now says **where a page actually ended up** when that is not where it
  was sent: `Arrived at ... (asked for ...)`. A site may decide the browser is
  not the sort it serves an address to and redirect --
  `youtube.com/tv` does exactly that unless the browser says it is a
  television -- and from the log that was indistinguishable from the address
  being wrong. Nothing is printed for a page that did not move.
- The client hints sent beside a `user_agent` now follow **it** rather than the
  browser underneath. Before, a panel claiming to be a Chromecast sent
  `Chrome/85` in one header and `"Chromium";v="141"` in the other.

## 2.2.0

- **`show_media`** -- a diagnostic for the one report nothing in the log could
  answer: a video that plays for a few seconds and stops. While a video is
  playing it prints the playhead and how many seconds are buffered **in front
  of it**, every two seconds, plus the frames the browser itself dropped. The
  media lines that existed before only appeared once something had already
  gone wrong, which is the wrong moment -- the evidence is in the seconds
  before the stall, when nothing fires and the log is silent. Off by default.
- **`locale`** -- the language pages are asked for, `en-US` unless you change
  it. Measured on the shipped browser: left to itself it sent **no
  `Accept-Language` header at all** and reported `en-US@posix` as its language,
  which no real browser produces. So every site served its own default language
  whatever the household speaks. Set it to `fr-FR` and YouTube, Jellyfin and
  the rest come up in French.
- **`user_agent`**, and a better browser when the installed one is missing --
  both for people trying to reach an account from a panel, which is where
  subscriptions live. Google refuses to sign a browser in when it can tell it
  is driven, so the answer for YouTube is its **television interface**, made
  for devices with a screen and no keyboard: you enter a code on your phone
  instead of a password. See **Google, and YouTube subscriptions** in the
  documentation.
- The fallback browser is now the **full Chromium** rather than the headless
  shell. Measured on the same page: the shell has no `window.chrome`, reports
  0 plugins where a real Chrome reports 5, says its PDF viewer is off, and
  answers `denied` where a real browser answers `default`. Costs a tenth more
  processor and nothing in frame rate. It is also taken when an installed
  browser exists but will not start, which the previous code did not do.

## 2.0.0

**The slug moved, so this is not an update -- it is a new add-on.** It was
`usb_display_panel`, inherited from Espressif's `usb_display`, and it stopped
describing anything the day the picture started arriving over Wi-Fi. Home
Assistant identifies an add-on by its slug, so the Supervisor sees a new one:
options do not carry over and `/data` starts empty.

See **Moving from the old add-on** in the documentation. In short: copy the old
add-on's options with **Edit in YAML**, paste them here, start this one, and
only then uninstall the old one. No option changed its name, type or meaning.
The panels' firmware is untouched -- nothing to reflash.

- Named **Portall** in the store, with an icon and a logo of its own.
- Service logos in the launcher: `home-assistant`, `jellyfin`, `plex`,
  `youtube`, `proxmox`, `unraid` and forty-five more, drawn from the add-on
  itself and never fetched.
- Icons by name, in French or in English -- `cuisine` or `kitchen`, `serrure`
  or `lock` -- 520 names onto 116 icons. Typing an emoji still works.
- The launcher takes a theme, a Tailwind colour, a wallpaper with a blur and a
  dim, groups of links, and a description under each name.
- Swipe sideways from the top-left corner to come home, as well as holding it,
  and the corner now shows itself when a page arrives.
- `--show-touches` says where a contact landed, where that is on the page and
  what the page has there.

## 1.58.0

- Coming home no longer leaves the panel showing the page it left: a still
  page paints once, so the frame at a navigation cannot be thrown away.

## 1.57.0

- Holding the corner survives a real finger: the gesture is cancelled by
  leaving the corner, not by a few pixels of wander.
- Startup says how long it took and how much of it was the browser.

## 1.56.0

- A panel started on the launcher opens Home Assistant logged in: the token is
  installed for the dashboard's own address rather than the launcher's, and it
  is no longer written into the storage of every other site a panel visits.

## 1.55.0

- The launcher is shipped in the image. It was imported and never copied, so
  the add-on died before serving a panel.

## 1.54.0

- A blank token field no longer stops a panel starting.
