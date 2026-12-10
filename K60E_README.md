<!-- SPDX-License-Identifier: MIT
     Copyright (c) 2024-2026 youkorr
     Part of the ESP32-P4 3D SDK K60E preview (developed in youkorr/esphome_esp-video, e3d_quality/) -->

> In this package the paths are from its root: `e3d_quality/sdk` is `sdk/`, and
> `e3d_quality/build_karting.py` is `build_karting.py`. The CI is "SDK 0.9 - K60E
> handoff", artifact `spacekarting-sdk09-k60e`. Edge smoothing (`aa`) is now OFF by
> default: measured on the Waveshare 7B it cost 14.7 ms of CPU a frame at 320x240.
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

## The apps (CI: "SDK 0.9 - K60E handoff", artifact `spacekarting-sdk09-k60e`)

Gil's Space Karting on this SDK, aimed at 60 frames a second: the 3D at
320x240 in Gil's own 400x240 surface, the HUD as Gil draws it. Each app
drives the race by itself for 2400 frames with the FPS counter on, then
writes `/sd/<app>.csv` (the SDK 0.3 columns plus `mean_aa_us`) and
`/sd/<app>_status.txt`, and quits.

| App | Dither | Round kart | Light (ambient, diffuse) |
|---|---|---|---|
| K60E Q16 | on | 16 sides | Gil's, 0.42 and 0.85 |
| K60E Q16 L58 | on | 16 sides | 0.58 and 0.80 |
| K60E Q16 L66 | on | 16 sides | 0.66 and 0.75 |

Gil's light leaves the faces turned from the sun at 42 % of their colour,
which reads as too dark on the panel; the two others raise that floor and
trim the direct light so the lit side does not wash out. They cost nothing.
The CSV also splits the geometry, CPU time over both cores: all of
draw_object (`mean_geo_work_us`), and of it the planar shadows, transforming
the vertices and lighting them. Every app is scaled to fit the Waveshare 7B's 1024x600
panel: 1000x600. The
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

### The second series (k60b_*), measured on the Waveshare 7B

| App | frame | geometry | raster | triangles |
|---|---|---|---|---|
| k60b_ref | 17.8 ms | 6.0 | 8.8 | 1508 |
| k60b_d, dithered | 19.2 ms | 6.0 | 10.1 | 1508 |
| k60b_q16, and the 16-sided kart | 20.6 ms | 7.2 | 10.4 | 1825 |
| k60b_hd16, at 640x480 | about 17 FPS | | | |

The colour checks once per triangle took the raster from 9.3 to 8.8 ms. The
dither costs 1.3 ms, the round kart 1.4 ms, nearly all of it geometry: about
4 us a triangle on the board against a quarter of the frame on a PC. The
status file said why in part: `prim_chunks=25, prim_chunks_sram=16`, which is
the engine's own cap of 8 a thread, reached with the internal heap still above
both reserves. So the cap is 14 now (`E3D_SRAM_CHUNKS`), still added one a
frame only while SRAM_RESERVE and DMA_RESERVE stay free, and the dithered
pixel loop does four pixels a turn with the row's thresholds in registers;
the pixels are identical, checked by hashing a whole race.

### The third and fourth series (k60c_*, k60d_*), measured on the Waveshare 7B

| q16, dithered | frame | geometry | raster | chunks in SRAM |
|---|---|---|---|---|
| k60b, plain dither loop, tiles of 16 | 20.6 ms | 7.2 | 10.4 | 16 |
| k60c and k60d_t16, unrolled loop, tiles of 16 | 22.5 ms | 7.9 | 11.5 | 6 |
| k60d_t8, unrolled loop, tiles of 8 | 22.9 ms | 7.5 | 12.2 | 11 |
| k60c_nd, no dither | 20.6 ms | 7.9 | 9.5 | 6 |

The third series was first read as "10 chunks of primitives in PSRAM cost
2 ms". The fourth corrects it: primitives in SRAM are worth about 0.7 ms of
geometry from 6 chunks to 16, and the rest of the 2 ms was the dithered
loop unrolled by four, which is 1.1 ms SLOWER on the board than the plain
one (on a PC it was as fast). It is undone. Tiles of 8 rows bought 0.4 ms of
geometry and cost 0.7 ms of raster: tiles stay at 16. How much SRAM a run
gets still varies from one launch to the next (6 to 16 chunks with Wi-Fi and
Bluetooth off), which is up to 0.7 ms.

Shown on the panel, q16 ran at 52 FPS (game60_400x240.csv), with a 9 ms PPA
pass to 1000x600: a frame over 16.7 ms is not held to 30 FPS here.
