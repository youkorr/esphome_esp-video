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

| App | What it is |
|---|---|
| Karting e3d OFF | Gil's Space Karting on the new engine, both passes off: the original picture, the FPS reference |
| Karting e3d ON | the same, dithering and edge smoothing on |
| Karting e3d ROUND | ON, plus a rounder kart (24 sides, curved along its length) and smoother canyon and tunnel walls |
| neon_r13_400, neon_r13_480, neon_r13_ref480, p4g_material_demo | the SDK's own demos, on the new engine |

Each Karting app has its own id and data folder, so it installs beside
Gil's Space Karting and changes nothing of it. Turn on the FPS counter in a
Karting app's settings to compare OFF and ON.

Copy `SDcard/apps/*` into the card's `apps` folder. Nothing is flashed.

`build_karting.py` builds the three Karting apps from a clean checkout of
giltal/ESP32_P4_3D_Engine at the revision in `sdk/reference/E3D_REVISION.txt`,
each from its own disposable copy; `--prepare-only DIR` writes the copies and
builds nothing.

Not measured on a board: the FPS cost of the two passes, and the two-core
edge pass (a PC build has one thread).
