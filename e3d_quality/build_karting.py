#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Gil's Space Karting on the improved e3d of sdk/, as automatic benchmarks for
60 frames a second: the 3D at 320x240 in Gil's own 400x240 surface, the race
driven by itself for 2400 frames with the FPS counter on, then a CSV and a
status file on the card (karting_bench.py, the SDK 0.3 format plus mean_aa_us).

  k60b_ref     Gil's picture and kart, no dither
  k60b_d       the same with dithering: what the dither costs
  k60b_q16     dithering and the round kart with 16 sides: the candidate for 60 FPS
  k60b_q24     dithering and the round kart with 24 sides, as k60_q_int was

All are scaled x2 (400x240 to 800x480, the Waveshare 7B exactly). The AA is
gone: measured on the board it cost 14.7 ms of CPU a frame. The status file
also says where the frame's memory went (prim_chunks, prim_chunks_sram,
tile_bufs_psram): primitives and tiles in PSRAM are the next suspect.

  python e3d_quality/build_karting.py --engine /tmp/e3d --launcher /tmp/launcher
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import karting_bench  # noqa: E402  (beside this file, found whatever the interpreter's flags)

SDK = HERE / "sdk"
OUT = HERE / "build" / "SDcard" / "apps"
replace = karting_bench.replace


# n stations in, 2n-1 out: the originals plus one on a Catmull-Rom curve between each pair
SMOOTH_PROFILE = """/* ── Models: nose along +x, y up, z to the right ─────────────────────────── */
static void smooth_profile(const float *x, const float *r, const float *y, int n, float *ox, float *or_, float *oy)
{
    const float *in[3] = { x, r, y };
    float *out[3] = { ox, or_, oy };
    for (int c = 0; c < 3; c++)
        for (int i = 0; i < n; i++) {
            out[c][2 * i] = in[c][i];
            if (i + 1 < n) {
                float p0 = in[c][i > 0 ? i - 1 : 0], p1 = in[c][i], p2 = in[c][i + 1], p3 = in[c][i + 2 < n ? i + 2 : n - 1];
                out[c][2 * i + 1] = 0.5625f * (p1 + p2) - 0.0625f * (p0 + p3);
            }
        }
    for (int i = 0; i < 2 * n - 1; i++)
        if (or_[i] < 0.02f)
            or_[i] = 0.02f;
}"""


def rounded(game, sides=24):
    """the rounder kart and smoother walls: same colours, collisions, track and detail range.
    sides: around the tub; 16 is the cheaper kart, its pods, nozzle, helmet and flame coarser too"""
    pod, helmet, flame = (16, "16, 10", 12) if sides >= 24 else (10, "12, 7", 8)
    gfx, kart, track = (game / f for f in ("gfx.c", "kart.c", "track.c"))
    s = gfx.read_text()
    s = replace(s, "#define RMAX_K 10", "#define RMAX_K 24")
    s = replace(s, "#define RMAX_S 8", "#define RMAX_S 16")
    gfx.write_text(s)
    s = kart.read_text()
    # the tub: the same 6 stations plus one on a curve between each pair, 24 sides
    s = replace(s, "b_round(xs, rs, yc, 6, 8, 0.6f, d->body",
                "float fx[11], fr[11], fy[11];\n        smooth_profile(xs, rs, yc, 6, fx, fr, fy);\n"
                f"        b_round(fx, fr, fy, 11, {sides}, 0.6f, d->body")
    s = replace(s, "/* ── Models: nose along +x, y up, z to the right ─────────────────────────── */", SMOOTH_PROFILE)
    # the pods and the flame share an anchor up to their colour
    s = replace(s, "b_round(xs, rs, yc, 3, 6, 1.f, d->dark", f"b_round(xs, rs, yc, 3, {pod}, 1.f, d->dark")
    s = replace(s, "b_round(xs, rs, yc, 3, 6, 1.f, 0xFFFFFF", f"b_round(xs, rs, yc, 3, {flame}, 1.f, 0xFFFFFF")
    s = replace(s, "b_round(xs, rs, yc, 2, 6, 1.f", f"b_round(xs, rs, yc, 2, {pod}, 1.f")
    s = replace(s, "0.3f, 8, 5, d->helmet", f"0.3f, {helmet}, d->helmet")
    s = replace(s, "return b_bake(35.f);", "return b_bake(52.f);")
    kart.write_text(s)
    # walls: smoother shading and softer tone jumps; the detail range is Gil's, for the 60 FPS budget
    s = track.read_text()
    s = replace(s, "0.92f + 0.12f * (hn(j0 + i * step, rows[k] + 20, s)", "0.98f + 0.04f * (hn(j0 + i * step, rows[k] + 20, s)")
    s = replace(s, "b_bake(kind == CK_OPEN ? 48.f : 20.f)", "b_bake(kind == CK_OPEN ? 65.f : 62.f)")
    s = replace(s, "float sh = ((j0 + i) & 1) ? 0.92f : 1.04f;", "float sh = ((j0 + i) & 1) ? 0.97f : 1.02f;")
    track.write_text(s)


def quality(game, dither, aa):
    """the two passes, set explicitly whatever the SDK's defaults"""
    p = game / "render.c"
    p.write_text(replace(p.read_text(), "    par->fog_keep_bg = true;",
                         f"    par->fog_keep_bg = true;\n    par->dither = {'true' if dither else 'false'};\n"
                         f"    par->aa = {1 if aa else 0};"))


def bench_main(game, name, label, scale):
    """the automatic race with the FPS counter and the CSV, one column more: mean_aa_us"""
    s = karting_bench.benchmark(karting_bench.prepare(game))
    s = replace(s, "uint64_t frame_us, geom_us, raster_us, update_us, scene_us, hud_us, submit_us, tris;",
                "uint64_t frame_us, geom_us, raster_us, update_us, scene_us, hud_us, submit_us, tris, aa_us;")
    s = replace(s, "accum.tris += st->tris_drawn;", "accum.tris += st->tris_drawn;\n            accum.aa_us += (uint64_t)st->t_aa_us;\n"
                "            if (st->prim_chunks > bench_chunks) { bench_chunks = st->prim_chunks; bench_chunks_sram = st->prim_chunks_sram; }\n"
                "            bench_tiles_psram = st->tile_bufs_psram;")
    # the memory the frame used, at its busiest: primitives in SRAM or PSRAM, tiles in PSRAM
    s = replace(s, "    unsigned bench_frames = 0;", "    unsigned bench_frames = 0;\n    int bench_chunks = 0, bench_chunks_sram = 0, bench_tiles_psram = 0;")
    s = replace(s, r'profile_allocated=%d\ncomplete=%d\n",', r'profile_allocated=%d\ncomplete=%d\nprim_chunks=%d\nprim_chunks_sram=%d\ntile_bufs_psram=%d\n",')
    s = replace(s, "profile!=NULL,bench_frames==2400);", "profile!=NULL,bench_frames==2400,bench_chunks,bench_chunks_sram,bench_tiles_psram);")
    s = replace(s, r"dma_sram_free,psram_free\n", r"dma_sram_free,psram_free,mean_aa_us\n")
    s = replace(s, r"%.2f,%lu,%lu,%lu,%lu\n", r"%.2f,%lu,%lu,%lu,%lu,%.2f\n")
    s = replace(s, "(unsigned long)r->psram);", "(unsigned long)r->psram, r->aa_us/n);")
    if scale != "PAPP_SCALE_FIT_ASPECT":
        s = replace(s, "p4g_papp_open(&g_present, W, H, PAPP_SCALE_FIT_ASPECT)", f"p4g_papp_open(&g_present, W, H, {scale})")
    s = s.replace("spacekarting_r5", name).replace("Space Karting R5", label)
    (game / "main.c").write_text(s)
    p = game / "build.py"
    p.write_text(replace(p.read_text(), 'papp_common.build("spacekarting"', f'papp_common.build("{name}"'))


FIT, INT = "PAPP_SCALE_FIT_ASPECT", "PAPP_SCALE_INTEGER"
VARIANTS = (  # name, label, dither, aa, sides around the round kart's tub (0: Gil's kart), scale
    ("k60b_ref", "K60B REF", False, False, 0, INT),
    ("k60b_d", "K60B D", True, False, 0, INT),
    ("k60b_q16", "K60B Q16", True, False, 16, INT),
    ("k60b_q24", "K60B Q24", True, False, 24, INT),
)


def prepare(engine, work, variant):
    """a copy of the engine checkout with sdk/'s e3d in it, the game changed for one app"""
    name, label, dither, aa, sides, scale = variant
    shutil.copytree(engine, work, ignore=shutil.ignore_patterns(".git", "build"))
    for part in ("include", "src"):
        shutil.rmtree(work / "e3d" / part)
        shutil.copytree(SDK / "e3d" / part, work / "e3d" / part)
    game = work / "game" / "spacekarting"
    if sides:
        rounded(game, sides)
    quality(game, dither, aa)
    bench_main(game, name, label, scale)
    return game


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", type=Path, required=True, help="a clean giltal/ESP32_P4_3D_Engine checkout")
    ap.add_argument("--launcher", type=Path, help="giltal/ESP32_P4_Launcher at the pinned revision")
    ap.add_argument("--prepare-only", type=Path, help="write the prepared copies here and build nothing")
    a = ap.parse_args()
    engine = a.engine.resolve()
    want = (SDK / "reference/E3D_REVISION.txt").read_text().strip()
    have = subprocess.check_output(["git", "-C", str(engine), "rev-parse", "HEAD"], text=True).strip()
    if have != want:
        raise SystemExit(f"Use the engine at {want}; found {have}")
    if a.prepare_only:
        for v in VARIANTS:
            prepare(engine, a.prepare_only / v[0], v)
            print("Prepared " + v[0])
        return
    if not a.launcher:
        raise SystemExit("--launcher is needed to build")
    env = dict(os.environ, PAPP_LAUNCHER=str(a.launcher.resolve()))
    for v in VARIANTS:
        name = v[0]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "engine"
            game = prepare(engine, work, v)
            subprocess.run([sys.executable, str(game / "build.py")], env=env, check=True)
            dest = OUT / name
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work / "build" / name / (name + ".papp"), dest)
            shutil.copy2(game / "icon.png", dest)
        print("Built " + name, flush=True)


if __name__ == "__main__":
    main()
