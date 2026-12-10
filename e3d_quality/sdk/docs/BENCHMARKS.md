# Measured reference: Neon Circuit R12/R13
These are hardware measurements of the **original reference apps** on the contributor's Waveshare ESP32-P4 setup, not measurements of the new SDK material API. Each app recorded 1800 scripted frames in windows of 60. Weighted FPS = 1e6*sum(frames)/sum(frames*mean_frame_us). Times below are weighted averages. Submission/frame-processing rates, not optical panel scan-out measurements.

| Reference | Resolution | FPS | Frame ms | Geometry ms | Raster ms | Mean drawn tris | Minimum free DMA KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| R12 | 400x240 | 47.55 | 21.031 | 1.555 | 18.398 | 617.34 | 110.20 |
| R12 | 480x288 | 35.87 | 27.877 | 1.512 | 25.267 | 625.00 | 92.26 |
| R13 UV | 400x240 | 54.26 | 18.430 | 1.782 | 15.581 | 709.51 | 108.94 |
| R13 UV | 480x288 | 40.28 | 24.827 | 1.740 | 21.994 | 718.66 | 89.87 |
| R13 REF | 480x288 | 35.08 | 28.510 | 1.740 | 25.691 | 718.66 | 90.00 |

Controlled R13 backdrop A/B: same scene and texture path, prepacked atlas addressing vs reference address arithmetic, 14.84% higher frame rate and 3.683 ms less per frame; same four bytes per pixel map. The scene changed from R12, so cross-generation comparison is not a controlled renderer-only test. Host R13 run 48473570955 confirmed 3622/5211 changed UV pixels at the two resolutions and exact backdrop A/B. The new SDK must be remeasured; don't attribute this gain to generic UV or bilinear sampling.

Earlier R13 build: https://github.com/youkorr/ESP32_P4_Launcher/actions/runs/48473570955
