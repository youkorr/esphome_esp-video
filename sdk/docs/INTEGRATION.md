# Integration notes

Prepared as an optional contribution from youkorr. e3d was ported and rebuilt for the
ESP32-P4 by Gil Tal from Michael Blostien's original engine; see the upstream source
and licence. No naming decision is made on behalf of the collaborators.

## How it fits
Link the SDK sources into a PAPP, as Gil's games do: no ABI extension and no new
Launcher service. The Launcher keeps loading, resources, audio, input and the
display: its two-buffer surfaces, its scaling with the PPA, and `papp_disp_blit`,
which `p4g_ppa_sprite.h` uses for sprites. The upstream SIMD dispatch for PIE and
ESPV is unchanged.

## Before a stable release
1. Host: the tests in tests/ (sprites, the PPA conversion, dithering, a 3D frame).
2. Build the PAPP apps with the pinned Launcher SDK and the ESP-IDF example with 5.5.6.
3. On an unmodified Launcher: `k60e_spr` (CPU against PPA sprites), `k60e_q16`, on at
   least the Waveshare 7B, Tab5 and Guition; SRAM, DMA and PSRAM free before and
   after; load and unload repeatedly.
4. Agree on the public API and the licences with Gil and Michael, then publish together.

Known limits: sprites are not scaled or turned by the CPU path (the PPA does both);
a MONO sprite with transparency becomes an A8 mask, which the PPA cannot scale.
