# SCARAB X-9 — v0.2 scenery
Original arcade time-trial for ESP32-P4 Launcher, by Mallow. Uses the SDK 0.9 K60E E3D source without renderer changes.

Graphite/copper swept carapace, amber cockpit, twin recessed orange turbines, pincer wings. 544-triangle closed ship mesh plus separate animated unlit engine cores. Procedural landscape and depth-tested gates; no external artwork. 400x240 RGB565 memory target, PAPP two-surface presentation with FIT_ASPECT, two rendering cores, dithering on, AA off. The simulated world has a straight road with offset gates (not a closed circuit), a 60-second limit and 24 gates, boost energy, shield damage and scoring.

## Play
Copy the two directories from SDcard/apps to the Launcher SD card. No flash.
- SCARAB X-9: automatic forward throttle; touch left/right thirds to steer, center to boost. Gamepad D-pad or left stick, B/R2 boost; keyboard arrows and Space. Touch/A/Enter retries after race. Launcher HOME exits.
- SCARAB X-9 BENCH: automatic 600-frame deterministic simulation (2 physics ticks/frame); outputs /sd/scarab_x9_bench.csv and /sd/scarab_x9_bench_status.txt. Game mode writes its most recent 7200-frame window on exit. FPS represents submitted frames, not physical display refresh. Engine-tone audio is non-blocking; status records whether the stream opened.

Benchmark first with Wi-Fi and Bluetooth off, then repeat with radios on. Target >40 FPS, not verified until board tests. The host test checks closed mesh, autopilot completion, missed-gate damage, four actual engine renders and stride padding; preview PPMs are from the actual scalar E3D renderer. The audio and inputs need device testing.

Build: ESP-IDF 5.5.6 environment, pinned Launcher in sdk/reference/LAUNCHER_SDK_REVISION.txt; python games/scarab_x9/build.py --launcher /path/to/launcher. SDK license and upstream credits retained. No native DIRECT, PNG sprite system, AI rivals, multiplayer, track editor, or textured metal materials in v0.1.

## v0.2 scenery (branch game/scarab-x9-scenery, on the SDK 0.9 showcase branch)
v0.1 measured on a Waveshare 7B: 600 frames at 16.55 ms (60.4 FPS, the panel's refresh), of which about 12.7 ms of work: geometry 2.2, raster 9.3, the rest simulation, HUD and sound. v0.2 spends part of that room on the picture; re-measure with SCARAB X-9 BENCH.

- Scenery, painted row by row by the background callback (`scenery.inc`): a dusk sky with twinkling stars, three bands of cloud lit from below, a low sun cut into bars with its glow, a far ridge and a near ridge of mesas with blinking spires that move apart as the ship slides. The ground is the plane under the camera, projected exactly with E3D's focal, pitch and height: the road is `TRACK_HALF` wide where the gates stand, follows the camera, and carries asphalt grain, seams, dashed lanes, red and white kerbs and a lit edge; the desert has dunes and stones. Detail is dropped on rows where a pixel covers more than it, and every row fades to the haze colour, which is also the fog colour.
- Pylons with lights every ten units along both edges, so speed shows; a dark patch on the ground under the ship.
- Ship: hull, canopy and pods lofted through Catmull-Rom sections, 824 triangles, ivory-copper top, gunmetal flanks, dark belly and tinted glass; scaled 0.62 (was 0.83) under a higher camera that follows it halfway.
- Silhouette smoothing on (`aa = 2`), dithering kept.
