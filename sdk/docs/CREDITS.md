# Credits and licensing
- Michael Blostien — original 3D engine lineage, as discussed by the collaborators; original source is referenced by e3d.
- Gil Tal — e3d ESP32-P4 port/rebuild, tiled rasterizer, SIMD lighting and Launcher/PAPP architecture. Upstream: https://github.com/giltal/ESP32_P4_3D_Engine at 208b41b2b46eb959c2e98f264c6b53ae3e537464; its LICENSE is preserved.
- youkorr — experimental render target, R13 material and backdrop extensions, SDK material API proposal, test scenes and measurements.
- youkorr, developed with Claude (K60E) — RGB565 ordered dithering, colour range checks once per triangle instead of per span, tiled edge smoothing, geometry and memory profiling in e3d_stats, the rounder Space Karting kart and the automatic K60 benchmarks, measured on a Waveshare 7B.

The SDK snapshot does not contain original third-party game assets or original PowerPC demo source. Keep all existing notices. The upstream MIT license applies to upstream code; the proposed additions are offered under the same MIT terms, subject to contributor review before an official joint release. This is not a claim of ownership of upstream code. No code from Quake, Savushkin-Jet or a3d imported. No external branding decided.
