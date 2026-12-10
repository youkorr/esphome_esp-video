# ESP32-P4 3D Graphics SDK — 0.1 preview

A neutral, source-based collaboration proposal for Gil Tal and Michael Blostien. This is a separate experimental SDK snapshot, not an official release or a replacement for the Launcher. e3d upstream revision: 208b41b2b46eb959c2e98f264c6b53ae3e537464. The engine is vendored with its upstream MIT license and notices intact. See docs/API.md, docs/BENCHMARKS.md, docs/INTEGRATION.md.

## Contents
- e3d/: portable geometry, tiled rasterizer, fixed-point SIMD lighting and memory operations, PAPP / ESP-IDF / desktop backends, plus the R13 reference metal path and an experimental reusable texture/material API.
- include/: RGB565 render target and PAPP zero-intermediate-copy adapter.
- examples/neon_r13/: reference scene retaining the R13 UV path and exact background lookup A/B.
- examples/material_demo/: neutral material sample, independent of Neon Circuit.
- examples/idf/: headless ESP-IDF example (no board or panel assumptions).
- tests/: host API, sampler and rendering checks.
- Sprites (`e3d_sprite.h`): black and white, 256 colours, RGB565 and RGB565 with alpha, made from PNGs by `tools/make_sprite.py` (see docs/API.md).
- Picture quality for every game: ordered dithering to RGB565, on by default, and edge smoothing, off by default because it is costly (see docs/API.md).

## Desktop
```sh
cmake -S . -B build/host
cmake --build build/host -j
ctest --test-dir build/host --output-on-failure
./build/host/material_demo build/host/material_demo.ppm
```
Requires CMake >= 3.16, a C compiler and libm. Host uses scalar paths and one renderer thread.

## PAPP (official Launcher SDK)
With ESP-IDF 5.5.6 environment activated and Python dependencies installed, clone Gil's Launcher, check out the pinned SDK commit in reference/LAUNCHER_SDK_REVISION.txt, then:
```sh
python tools/build_papp.py --launcher /path/to/ESP32_P4_Launcher
```
Copy build/SDcard/apps/ to your SD card. This does not flash or modify the Launcher. ABI compatibility and performance must be confirmed on the unmodified official firmware. Existing games do not need this SDK.

## Standalone ESP-IDF (headless smoke test)
```sh
cd examples/idf
idf.py set-target esp32p4
idf.py build
```
The sample renders into a buffer and logs a checksum; your board integration supplies panel presentation. No new board firmware is distributed by this SDK.

## Status
R13 reference scene was built and run on the contributor's P4 experimental Launcher. The new material API is a preview and not the same benchmarked binary. Explicit vertex UV, nearest and optional bilinear sampling, up to 4 supplied mip levels and emissive minimum lighting are implemented for the fast projected path. Near-plane/guard-band-clipped geometry currently falls back to original Gouraud. No PBR, transparency, general multi-light support or texture-specific SIMD claimed. See docs/INTEGRATION.md for validation gates. No official upstream approval implied.
