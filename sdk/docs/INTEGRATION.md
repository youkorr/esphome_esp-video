# Integration / collaboration notes

Prepared as an optional contribution from youkorr. e3d was ported/rebuilt for ESP32-P4 by Gil Tal from Michael Blostien's original engine; see upstream source and license. No naming decision on behalf of collaborators. The network RX work is a separate project, not a dependency of this SDK.

## Integration strategy
Start with static linking the SDK sources into a PAPP. No ABI extension or new Launcher services. The Launcher remains in charge of loading, resources, audio, input and PPA display composition. Native ESP-IDF uses the existing e3d platform layer; panel driver integration is application/board-specific. Preserve the upstream SIMD dispatch for PIE v1.x and ESPV v3.x; unknown revision uses C. No claim that generic UV rasterization is vectorized.

## Gates before stable release
1. Host: sampler corner cases, material slot validation, depth-tested texture render, unchanged original path, padded stride, R13 backdrop equality.
2. Build PAPP with the pinned official SDK and ESP-IDF component with 5.5.6.
3. On unmodified official Launcher test at least Tab5 and Guition; test both silicon generations, controller exit and repeated load/unload, SRAM/DMA and PSRAM before/after, no resource leak.
4. Benchmark identical scenes nearest vs bilinear, mip disabled vs enabled, one vs two cores. Verify clipping transition; extend UV through clipping before general production use.
5. Agree on public API and licenses with Gil/Michael, then publish a stable release together.

Known limits: experimental per-object material slot, borrowed arrays, per-vertex byte UV, opaque RGB565, luminance-only lighting, mip heuristic, Gouraud fallback for clipped triangles, no dynamic lights, no general texture SIMD. The R13 optimized backdrop is a specific reference scene, not a generic tunnel renderer requirement. PPA hardware access belongs to the platform/Launcher, not the 3D math library.
