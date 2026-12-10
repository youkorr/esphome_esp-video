# ESP32-P4 3D SDK 0.9 — K60E collaboration preview

Prepared for Gil Tal and Michael Blostien by **Mallow (youkorr)**.

This is a focused handoff of the K60E engine and game benchmarks developed with Claude, not a new game engine or an official upstream release. The goal is to share useful, hardware-oriented work with Gil while retaining the existing E3D/PAPP architecture.

Source: `youkorr/esphome_esp-video` commit `e1de1548e4812e5439e8e6f157acfbca01741ac3`, directory `e3d_quality/`. The SDK source, build scripts, examples, tests and original copyright/license notices are preserved; the only code change since is edge smoothing (`aa`) off by default. No 0.7/0.8 triangle-cache experiments are merged. The original source documentation is retained in [K60E_README.md](K60E_README.md) and [sdk/README.md](sdk/README.md); the historical 0.1 heading in the latter refers to the base snapshot.

## Contents

- `sdk/e3d/`: E3D geometry, tiled rasterizer, K60E RGB565 dithering, triangle/span colour shortcuts, optional tiled edge smoothing (off by default: 14.7 ms of CPU a frame measured on the Waveshare 7B at 320x240) and detailed geometry profiling. Existing separate PIE/ESPV SIMD lighting and memory backends.
- `sdk/e3d/include/e3d_sprite.h`, `sdk/tools/make_sprite.py`: sprites in black and white, 256 colours, RGB565 and RGB565 with alpha, made from PNGs (alpha included) by a Python tool, as Gil asked in his review of the FRS.
- `sdk/include/`: memory render target and PAPP presentation adapter.
- `sdk/examples/`, `sdk/tests/`: host and headless ESP-IDF examples, material/visual tests.
- `build_karting.py`, `karting_bench.py`, `hd_hud.h`: reproducible K60E builds using Gil's pinned engine and Launcher SDK; no changes to upstream repositories.
- `K60E_README.md`: original design notes, measured historical benchmarks and tuning decisions.
- `sdk/LICENSE`, `sdk/docs/CREDITS.md`: original licensing and attribution, including Michael Blostien, Gil Tal and youkorr.

## Benchmark configurations

All K60E variants use a 320x240 3D viewport in a 400x240 RGB565 work surface, 16 circumferential hull sides and 11 longitudinal stations, 16-row raster tiles, dithering enabled and AA disabled. The original geometry range and PAPP FIT_ASPECT presentation are preserved.

| App | Ambient | Diffuse |
| --- | ---: | ---: |
| K60E Q16 | 0.42 | 0.85 |
| K60E Q16 L58 | 0.58 | 0.80 |
| K60E Q16 L66 | 0.66 | 0.75 |

Mallow reports over 40 FPS on the Waveshare 7B ESP32-P4 rev 1.3, Wi-Fi and Bluetooth disabled, audio active. The new K60E CSV logs were not supplied at handoff; the report is not a verified average or display-refresh rate. All three builds run a deterministic 2400-frame race and write separate CSV and status files. Validate V3 silicon and radio-active configurations separately. Successful compilation is not hardware verification.

## Build and validate

Desktop:
```sh
cmake -S sdk -B build/host
cmake --build build/host -j2
ctest --test-dir build/host --output-on-failure
```

ESP-IDF 5.5.6 headless example:
```sh
cd sdk/examples/idf
idf.py set-target esp32p4
idf.py build
```

PAPP benchmarks: activate ESP-IDF 5.5.6, check out Gil's engine and Launcher at the revisions in `sdk/reference/`, then:
```sh
python build_karting.py --engine /path/to/ESP32_P4_3D_Engine --launcher /path/to/ESP32_P4_Launcher
```
Copy `build/SDcard/apps/` to the SD card's apps directory. No firmware flashing. The scripts use disposable engine copies.

## Scope and limitations

Keep all existing license notices and credits. This is a reviewable contribution, not a claim of authorship of Gil's or Michael's engine. The optimized scalar colour path is inherited from K60E; the historical race-hash check is not a proof of equivalence for all scenes. The separate PIE/ESPV backends are inherited, not a new fully SIMD RGB565 rasterizer. Native LCD framebuffer pointer switching is not implemented by this handoff; the PAPP render target adapter avoids an intermediate app copy but the compositor can still scale/rotate through PPA. No commitment to 40 FPS at HD resolutions or with radios active.

The branch is independent; main and previous SDK branches are unchanged.
