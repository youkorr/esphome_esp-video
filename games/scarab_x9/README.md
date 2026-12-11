# SCARAB X-9 V0.2.1 — Gil SDK + Showcase AA2

Game by Mallow. Based on Gil-oriented SDK commit ec099bdf9523aa03a29b72deead5ef8f5ae300e2, AA2 filter from Claude Showcase 6d15a63f6b67b0ede8b246964ae46720c33573b4, V0.1 game b65f9a7b6a4bb2a8014d5160abd735140d640305. The two source branches and main are unchanged. The original 544-triangle model and game physics are kept for A/B measurement.

The renderer composes the two RGB565A8 turbine halos in its tiled colour buffers, after fog and optional AA2 and before framebuffer copy. Glows are procedural screen overlays projected from actual engine centres, not depth-tested particles. The existing 3D engine cores remain in all modes. Dithering remains explicitly enabled. The Gil SDK limits primitive SRAM chunks to 8 per worker and retains the DMA reserve. The AA2 filter needs two rows of scratch per active worker (3200 bytes total at 400px on two cores); allocated lazily before dispatch, can fall back to PSRAM or skip AA if allocation fails. AA2 processes depth edges within each band only; possible band seam discontinuities are inherited. No full PNG decoder or restored material API. Host builds use one real worker; actual dual-core behaviour requires hardware.

## Install
Copy SDcard/apps to SD, keep V0.1 if wanted (distinct IDs). No firmware flash. Game60 BT2 with Ortho RX is compatible in principle; confirm on hardware.

- SCARAB X-9 V021: interactive, tile sprites + AA2. Touch left/right thirds or gamepad/keyboard; centre or B/R2/Space boosts. A/Enter/touch retries.
- SCARAB X-9 V021 BENCH: 2400 frames, four phases of 600; reset deterministic simulation before each phase, 2 ticks/frame, identical scene sequence: REF (no halo, no AA), CPU (halo after e3d_end), TILE (halo via queue), TILE_AA2 (same halo plus AA2). All use Gil base. Initial allocations may affect first phase; compare rows after first 60 frames if necessary. No FPS guarantee.

Files /sd/scarab_x9_v021_bench.csv and /sd/scarab_x9_v021_bench_status.txt. FPS is submitted frames, not physical refresh. CPU microseconds for AA and queued sprite work summed over both cores (not additional wall time); AA band count, queue failures, actual worker count, SRAM/PSRAM diagnostic snapshots, phase ticks/score and audio start recorded. CPU overlay time included in total frame time, not tile_sprite_cpu_us. AA_frames should be 600 in a complete bench; compare phase scores/ticks. Test radios off first, then on. All target results pending.

Host: CMake/CTest checks upstream sprite tests, silhouette test and actual game renders in all four modes. CPU and tile overlay images must match bit-for-bit; AA2 must change pixels and leave stride padding unchanged. PPM filenames encode original scene frame*4 + mode (0 REF,1 CPU,2 TILE,3 AA2). 

## V0.2.1 audio
Replaces low-amplitude frame-delta mono tone with original turbine harmonics/noise and gate, miss, boost and completion effects. Stereo S16 22050 Hz with 120 ms requested ring, bounded nonblocking refill to 85 ms, startup cue, gain 100% within the app (launcher master volume unchanged). Host verifies stereo samples and signal peak and effect envelope. Actual speaker/Bluetooth routing depends on Launcher; no firmware changes. Status logs accepted/played PCM frames, underruns, capacity, output rate and peak; if played > 0 but silence remains, investigate Launcher codec/PA/BT tap, not just sound synthesis. No guarantee of audible hardware playback before testing.
