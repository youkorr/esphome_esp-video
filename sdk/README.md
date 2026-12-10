# ESP32-P4 3D SDK 0.9

e3d, Gil Tal's engine (upstream revision in reference/E3D_REVISION.txt, licence
intact), with sprites, dithering (off by default), a faster colour path and more
timing statistics. See docs/API.md and docs/INTEGRATION.md.

## Contents
- e3d/: the engine, as an ESP-IDF component and for PAPP builds; `e3d_sprite.h` for sprites.
- include/: the RGB565 render target, the PAPP adapter, PPA sprites (`p4g_ppa_sprite.h`)
  and the FPS counter.
- examples/hello/: a whole frame, 3D and a sprite; examples/idf/ runs it headless.
- examples/sprite_demo/: the four sprite formats, timed, on the Launcher.
- examples/sprite_bench/: 18 sprites drawn by nobody, the CPU and the PPA in turn.
- tools/: `make_sprite.py` (PNG to sprite) and `build_papp.py`.
- tests/: host checks.

## Desktop
```sh
cmake -S . -B build/host
cmake --build build/host -j
ctest --test-dir build/host --output-on-failure
./build/host/hello_test build/host/hello.ppm
```
Requires CMake >= 3.16, a C compiler and libm (and Pillow to test the sprite tool).

## PAPP (official Launcher SDK)
With ESP-IDF 5.5.6 and Gil's Launcher at reference/LAUNCHER_SDK_REVISION.txt:
```sh
python tools/build_papp.py --launcher /path/to/ESP32_P4_Launcher
```
Copy build/SDcard/apps/ to the SD card. Nothing is flashed. Existing games do not
need this SDK.
