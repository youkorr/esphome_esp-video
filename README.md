# ESP32-P4 3D SDK 0.9, as Gil reviewed it

Prepared for Gil Tal and Michael Blostien by **Mallow (youkorr)**, developed with
Claude. This branch keeps what Gil took from the 0.9 preview and leaves out what he
did not:

| From Gil's review | Here |
|---|---|
| Sprites (`e3d_sprite.h`, `make_sprite.py`): take it | yes, and they can be drawn by the PPA (`p4g_ppa_sprite.h`) or by the renderer in its bands (`e3d_sprite_queue`) |
| Faster colour path: take it | yes; the picture is the same |
| Dithering: take it, off by default | yes, `e3d_params.dither` is `false` unless a game sets it |
| More timing stats: take it | yes, the geometry split and the primitive chunks in `e3d_stats` |
| Edge smoothing (`aa`): leave it out | removed |
| Textures (`e3d_material`): later | not in this branch |
| `E3D_TEXTURED` and `r13_metal`: leave it out | removed |
| More internal-SRAM chunks (8 to 14): leave it out | back to 8; `-DE3D_SRAM_CHUNKS=n` if a game wants more |

Against Gil's engine at `sdk/reference/E3D_REVISION.txt`, `e3d.h` gains `dither`
and the stats, `e3d_render.c` the dither, the colour shortcut and the timers, and
`e3d.c` one `#include` at its end for the sprites; `e3d_render.c` also draws the
queued sprites into each band. Nothing else in the engine moves.

## Sprites, three ways

- **By the CPU after `e3d_end`** (`e3d_sprite_draw`), as any HUD.
- **By the PPA** (`p4g_ppa_sprite.h`): the Launcher already draws pictures with the
  PPA (`papp_disp_blit`). An e3d sprite is converted once into memory the PPA can
  read and drawn there. Measured on a Waveshare 7B with 18 small sprites: 3.19 ms
  a frame against 1.45 ms by the CPU, about 170 us a blit whatever its size, so
  it is for large, scaled, turned or mirrored sprites.
- **By the renderer** (`e3d_sprite_queue`, new): queued between `e3d_begin` and
  `e3d_end`, drawn into each band while it is still in internal SRAM, by the core
  that drew it, so both cores share the work and nothing of it touches PSRAM. The
  same picture as the CPU path.

`k60e_spr` races Space Karting with 18 sprites over it, drawn by nobody and each of
the three ways in turn, 300 frames each, and writes `/sd/k60e_spr_status.txt`. The
renderer's way is not measured on the board yet.

## Build and check

Desktop (sprites, the PPA conversion against a model of its blend, dithering, a 3D
frame with one and two threads):
```sh
pip install pillow
cmake -S sdk -B build/host
cmake --build build/host -j2
ctest --test-dir build/host --output-on-failure
```

ESP-IDF 5.5.6, headless (`examples/hello` 120 times into a buffer):
```sh
cd sdk/examples/idf
idf.py set-target esp32p4
idf.py build
```

PAPP apps, with Gil's engine and Launcher at the revisions in `sdk/reference/`:
```sh
python build_karting.py --engine /path/to/ESP32_P4_3D_Engine --launcher /path/to/ESP32_P4_Launcher
python sdk/tools/build_papp.py --launcher /path/to/ESP32_P4_Launcher
```
`k60e_q16` (Space Karting with dithering asked for and a rounder kart), `k60e_spr`
(the same with the sprite benchmark) and `p4g_sprite_demo`. Copy `build/SDcard/apps/`
and `sdk/build/SDcard/apps/` into the card's `apps` folder; nothing is flashed.

## Licence

Gil's engine keeps its own licence in `sdk/LICENSE`; the additions are MIT, see
`LICENSE` and `sdk/docs/CREDITS.md`. No upstream repository is changed.
