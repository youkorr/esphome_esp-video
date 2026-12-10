<!-- SPDX-License-Identifier: MIT
     Copyright (c) 2024-2026 youkorr
     Part of Portall: https://github.com/youkorr/esphome_esp-video -->
# e3d quality: a smoother picture for every game on the 3D SDK

`sdk/` is the ESP32-P4 3D SDK preview (youkorr/ESP32_P4_Launcher, branch
`sdk/esp32p4-3d-preview`, commit 8cd2c23) with two passes in its e3d engine,
on by default, so a game rebuilt on it changes look without a line changed:

- **dither**: smooth shading reaches RGB565 through a fixed 4x4 pattern
  instead of falling into bands of 8 (red, blue) and 4 (green).
- **aa**: after the frame, stair steps are softened towards the neighbour
  across the edge; straight edges and flat areas are never touched. Split
  over both cores, with exactly the one-core result.

Both are settings in `e3d_params` (`dither`, `aa`); `e3d_stats.t_aa_us` says
what the edge pass costs. See `sdk/docs/API.md`.

## The apps (CI: "e3d quality (3D SDK apps)", artifact `e3d-quality-SDcard`)

Gil's Space Karting on this SDK, aimed at 60 frames a second: the 3D at
320x240 in Gil's own 400x240 surface, the HUD as Gil draws it. Each app
drives the race by itself for 2400 frames with the FPS counter on, then
writes `/sd/<app>.csv` (the SDK 0.3 columns plus `mean_aa_us`) and
`/sd/<app>_status.txt`, and quits.

| App | Dither | AA | Round kart, smoother walls | PPA scaling |
|---|---|---|---|---|
| K60 REF FIT | off | off | no (Gil's) | fit the panel |
| K60 REF INT | off | off | no | x2, 800x480 with borders |
| K60 Q FIT | on | off | yes | fit the panel |
| K60 Q INT | on | off | yes | x2 |
| K60 QAA INT | on | on | yes | x2 |

REF against Q is what the quality costs, Q INT against QAA INT what the AA
costs, FIT against INT what the Launcher's PPA pass costs (a smaller output
under `PAPP_SCALE_INTEGER`). Each app has its own id and data folder, so it
installs beside Gil's Space Karting. Copy `SDcard/apps/*` into the card's
`apps` folder; nothing is flashed.

`build_karting.py` builds them from a clean checkout of
giltal/ESP32_P4_3D_Engine at `sdk/reference/E3D_REVISION.txt`, each from a
disposable copy; `--prepare-only DIR` writes the copies and builds nothing.
`karting_bench.py` is the SDK 0.3 benchmark code (prepare, benchmark),
copied unchanged.

## What the Waveshare measured, and what changed for it

SDK 0.3 at 640x480 with every pass on: 98 ms a frame, of which this AA
30.7 ms as a pass over the frame in PSRAM. The AA now runs in each band's
tile in internal SRAM, on the core that drew it, and only the two rows at
each band seam are done afterwards from the frame. Dithering skips its
per-pixel clamps on every span that cannot reach full white.

Not measured on a board yet: everything above. A PC has one thread and
caches that hide PSRAM, so its timings cannot show either change.
