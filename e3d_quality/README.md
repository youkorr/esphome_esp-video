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

| App | Dither | Round kart, smoother walls | 3D |
|---|---|---|---|
| K60B REF | off | no (Gil's) | 320x240 |
| K60B D | on | no | 320x240 |
| K60B Q16 | on | yes, 16 sides | 320x240 |
| K60B Q24 | on | yes, 24 sides | 320x240 |
| K60B HD16 | on | yes, 16 sides | 640x480 |

REF against D is what the dither costs, D against Q16 and Q24 what the round
kart costs, Q16 against HD16 what the resolution costs. Every app is scaled to
fit the Waveshare 7B's 1024x600 panel: 1000x600. HD16 is SDK 0.3's high
resolution (`hd_hud.h`, unchanged): the 3D at 640x480 in an 800x480 surface,
Gil's HUD drawn at 400x240 and doubled. The
status file also says where the frame's memory went: `prim_chunks` (chunks
of 128 primitives used at the busiest frame), `prim_chunks_sram` (of them in
internal SRAM, the rest in PSRAM) and `tile_bufs_psram` (tile buffers that
did not fit in SRAM). Each app has its own id and data folder, so it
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

### The first series (k60_*), measured on the Waveshare 7B

| App | triangles | geometry | raster | AA | frame |
|---|---|---|---|---|---|
| k60_ref_fit | ~1450 | 6 ms | 9.3 ms | - | 18.5 ms |
| k60_q_fit | ~2100 | 9 ms | 11.7 ms | - | 24 ms |
| k60_qaa_int | ~2100 | 8 ms | 20 ms | 14.7 ms CPU | 31 ms |

At 60 Hz a frame over 16.7 ms is shown every second refresh, so all of them
were shown at about 30 FPS. The AA is gone for that. FIT against INT was
1 ms, so the PPA pass is no longer what holds a frame back.

The rasteriser now decides once per triangle whether its colours can need
clamping (the corners clear of 0 and of white by a margin, no gradient steep
enough for rounding to matter) instead of three clamps and three range
checks on every span: most spans are a few pixels long. The pixels are
identical, checked by hashing every frame of a race with the old and the new
engine; on a PC the raster is 8 to 15 % faster. A round kart only near the
camera was tried and dropped: in a race the karts stay within 35 m of it.

