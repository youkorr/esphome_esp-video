#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of the ESP32-P4 3D SDK K60E preview (developed in youkorr/esphome_esp-video, e3d_quality/)
"""Gil's Space Karting on the improved e3d of sdk/, as automatic benchmarks for
60 frames a second: the 3D at 320x240 in Gil's own 400x240 surface, the race
driven by itself for 2400 frames with the FPS counter on, then a CSV and a
status file on the card (karting_bench.py, the SDK 0.3 format plus mean_aa_us).

  k60e_q16        dithering and the round kart (16 sides), Gil's light
  k60e_q16_l58    the same with more light: ambient 0.58, diffuse 0.80
  k60e_q16_l66    the same with more still: ambient 0.66, diffuse 0.75
  k60e_spr        k60e_q16 with 18 sprites over the race, drawn by nobody, the
                  CPU and the PPA in turn; the status file compares them

The CSV also splits the geometry: mean_geo_work_us (all of it, CPU time over
both cores), of it mean_geo_shadow_us, mean_geo_xform_us, mean_geo_light_us.

All fill the Waveshare 7B's 1024x600 panel (scaled to fit: 400x240 to 1000x600,
800x480 to 1000x600). The AA is
gone: measured on the board it cost 14.7 ms of CPU a frame. The status file
also says where the frame's memory went (prim_chunks, prim_chunks_sram,
tile_bufs_psram): primitives and tiles in PSRAM are the next suspect.

  python build_karting.py --engine /tmp/e3d --launcher /tmp/launcher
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


def lighting(game, ambient, diffuse):
    """more light: Gil's ambient 0.42 and diffuse 0.85 leave the faces turned from the sun dark"""
    p = game / "render.c"
    s = replace(p.read_text(), "par->ambient = 0.42f;", f"par->ambient = {ambient}f;")
    p.write_text(replace(s, "par->diffuse = 0.85f;", f"par->diffuse = {diffuse}f;"))


def quality(game, dither, aa):
    """the two passes, set explicitly whatever the SDK's defaults"""
    p = game / "render.c"
    p.write_text(replace(p.read_text(), "    par->fog_keep_bg = true;",
                         f"    par->fog_keep_bg = true;\n    par->dither = {'true' if dither else 'false'};\n"
                         f"    par->aa = {1 if aa else 0};"))


def highres(game):
    """the 3D at 640x480 in an 800x480 surface, Gil's HUD drawn at 400x240 and doubled:
    SDK 0.3's high-resolution benchmark (hd_hud.h beside this file), unchanged"""
    main, render = game / "main.c", game / "render.c"
    m = main.read_text()
    for old, new in (
        ('#include "p4g_papp.h"', '#include "p4g_papp.h"\n#include "hd_hud.h"'),
        ("p4g_papp_open(&g_present, W, H,", "p4g_papp_open(&g_present, 2*W, 2*H,"),
        ("    e3d_t *e = e3d_create(VW, H, 2);",
         "    uint16_t *logical = papp_alloc((size_t)W*H*sizeof(uint16_t), PAPP_MEM_LARGE, 64);\n    e3d_t *e = e3d_create(2*VW, 2*H, 2);"),
        ("bool ok = g_surf && e;", "bool ok = g_surf && e && logical;"),
        ("        p4g_papp_close(&g_present);\n        return 1;", "        p4g_papp_close(&g_present);\n        if(logical) papp_free(logical);\n        return 1;"),
        ("        uint16_t *px = g_present.target.pixels;", "        uint16_t *hd = g_present.target.pixels;\n        uint16_t *px = logical;"),
        ("if (stride != W)", "if (stride != 2*W)"),
        ("e3d_begin(e, px + VX, W);", "e3d_begin(e, hd + 2*VX, 2*W);"),
        ("        int64_t t3 = papp_time_us();", "        int64_t t3 = papp_time_us();\n        hd_hud_begin(px,hd);"),
        ("        int64_t p0 = papp_time_us();", "        hd_hud_end(px,hd);\n        int64_t p0 = papp_time_us();"),
        ("\n    p4g_papp_close(&g_present);", "\n    p4g_papp_close(&g_present);\n    papp_free(logical);"),
    ):
        m = replace(m, old, new)
    main.write_text(m)
    r = render.read_text()
    for old, new in (
        ("static uint16_t s_col[VW];", "static uint16_t s_col[2*VW];"),
        ("static uint16_t s_sky[H], s_mesa_c[H];", "static uint16_t s_sky[2*H], s_mesa_c[2*H];"),
        ("H * 0.5f - FOCAL * tanf", "H - 2*FOCAL * tanf"),
        ("y < H; y++", "y < 2*H; y++"),
        ("/ 22.f", "/ 44.f"),
        ("x < VW; x++", "x < 2*VW; x++"),
        ("VW * 0.5f) / FOCAL", "VW) / (2*FOCAL)"),
        ("if (up > 20)", "if (up > 40)"),
        ("s_far[s_col[x]] >= up", "2*s_far[s_col[x]] >= up"),
        ("e3d_set_focal(e, FOCAL);", "e3d_set_focal(e, 2*FOCAL);"),
    ):
        r = replace(r, old, new)
    render.write_text(r)
    shutil.copyfile(HERE / "hd_hud.h", game / "hd_hud.h")


def bench_main(game, name, label, scale):
    """the automatic race with the FPS counter and the CSV, one column more: mean_aa_us"""
    s = karting_bench.benchmark(karting_bench.prepare(game))
    s = replace(s, "uint64_t frame_us, geom_us, raster_us, update_us, scene_us, hud_us, submit_us, tris;",
                "uint64_t frame_us, geom_us, raster_us, update_us, scene_us, hud_us, submit_us, tris, aa_us, gwork, gshadow, gxform, glight;")
    s = replace(s, "accum.tris += st->tris_drawn;", "accum.tris += st->tris_drawn;\n            accum.aa_us += (uint64_t)st->t_aa_us;\n"
                "            accum.gwork += (uint64_t)st->t_geo_work_us; accum.gshadow += (uint64_t)st->t_geo_shadow_us;\n"
                "            accum.gxform += (uint64_t)st->t_geo_xform_us; accum.glight += (uint64_t)st->t_geo_light_us;\n"
                "            if (st->prim_chunks > bench_chunks) { bench_chunks = st->prim_chunks; bench_chunks_sram = st->prim_chunks_sram; }\n"
                "            bench_tiles_psram = st->tile_bufs_psram;")
    # the memory the frame used, at its busiest: primitives in SRAM or PSRAM, tiles in PSRAM
    s = replace(s, "    unsigned bench_frames = 0;", "    unsigned bench_frames = 0;\n    int bench_chunks = 0, bench_chunks_sram = 0, bench_tiles_psram = 0;")
    s = replace(s, r'profile_allocated=%d\ncomplete=%d\n",', r'profile_allocated=%d\ncomplete=%d\nprim_chunks=%d\nprim_chunks_sram=%d\ntile_bufs_psram=%d\n",')
    s = replace(s, "profile!=NULL,bench_frames==2400);", "profile!=NULL,bench_frames==2400,bench_chunks,bench_chunks_sram,bench_tiles_psram);")
    s = replace(s, r"dma_sram_free,psram_free\n", r"dma_sram_free,psram_free,mean_aa_us,mean_geo_work_us,mean_geo_shadow_us,mean_geo_xform_us,mean_geo_light_us\n")
    s = replace(s, r"%.2f,%lu,%lu,%lu,%lu\n", r"%.2f,%lu,%lu,%lu,%lu,%.2f,%.2f,%.2f,%.2f,%.2f\n")
    s = replace(s, "(unsigned long)r->psram);", "(unsigned long)r->psram, r->aa_us/n, r->gwork/n, r->gshadow/n, r->gxform/n, r->glight/n);")
    if scale != "PAPP_SCALE_FIT_ASPECT":
        s = replace(s, "p4g_papp_open(&g_present, W, H, PAPP_SCALE_FIT_ASPECT)", f"p4g_papp_open(&g_present, W, H, {scale})")
    s = s.replace("spacekarting_r5", name).replace("Space Karting R5", label)
    (game / "main.c").write_text(s)
    p = game / "build.py"
    p.write_text(replace(p.read_text(), 'papp_common.build("spacekarting"', f'papp_common.build("{name}"'))


def sprites(game, name):
    """18 sprites over the race, drawn in turn by nobody, the CPU and the PPA (300 racing
    frames each, sdk/examples/sprite_bench/sprite_overlay.h); the status file says what each cost"""
    bench = SDK / "examples" / "sprite_bench" / "sprite_overlay.h"
    o = bench.read_text()
    for asset in ("icon_mono", "kart_pal8", "orb_rgba"):
        o = replace(o, f'#include "../sprite_demo/assets/{asset}.h"', f'#include "{asset}.h"')
        shutil.copyfile(SDK / "examples" / "sprite_demo" / "assets" / f"{asset}.h", game / f"{asset}.h")
    (game / "sprite_overlay.h").write_text(o)
    shutil.copyfile(SDK / "include" / "p4g_ppa_sprite.h", game / "p4g_ppa_sprite.h")
    m = game / "main.c"
    s = m.read_text()
    s = replace(s, '#include "p4g_papp.h"', '#include "p4g_papp.h"\n#include "sprite_overlay.h"\nstatic spr_overlay g_ov;\nstatic bool g_ov_ok;')
    s = replace(s, "        if (g_show_fps && !g_icon) p4g_draw_fps(px, W, W, H, hud_fps, hud_valid);",
                "        if (racing && g_ov_ok) spr_overlay_draw(&g_ov, px, stride, W, H, &g_present);\n"
                "        if (g_show_fps && !g_icon) p4g_draw_fps(px, W, W, H, hud_fps, hud_valid);")
    s = replace(s, "        if (profile && racing) {\n            const e3d_stats *st = e3d_get_stats(e);\n            ++accum.frames;",
                "        if (racing && g_ov_ok) spr_overlay_frame(&g_ov, p1 - now);\n"
                "        if (profile && racing) {\n            const e3d_stats *st = e3d_get_stats(e);\n            ++accum.frames;")
    s = replace(s, "bench_chunks,bench_chunks_sram,bench_tiles_psram);\n        fclose(status_file);",
                "bench_chunks,bench_chunks_sram,bench_tiles_psram);\n        if (g_ov_ok) spr_overlay_report(&g_ov, status_file);\n"
                "        fclose(status_file);")
    s = replace(s, "    if (p4g_papp_open(&g_present, W, H, PAPP_SCALE_FIT_ASPECT))",
                "    g_ov_ok = spr_overlay_init(&g_ov);\n    if (!g_ov_ok) papp_log(\"%s: no sprites\\n\", \"" + name + "\");\n"
                "    if (p4g_papp_open(&g_present, W, H, PAPP_SCALE_FIT_ASPECT))")
    m.write_text(s)


FIT, INT = "PAPP_SCALE_FIT_ASPECT", "PAPP_SCALE_INTEGER"
VARIANTS = (  # name, label, dither, aa, sides of the round kart's tub (0: Gil's), 640x480,
              # SRAM chunks a thread (None: the SDK's 14), tile rows, (ambient, diffuse) or None, scale,
              # the sprite benchmark over the race
    ("k60e_q16", "K60E Q16", True, False, 16, False, None, 16, None, FIT, False),
    ("k60e_q16_l58", "K60E Q16 L58", True, False, 16, False, None, 16, ("0.58", "0.80"), FIT, False),
    ("k60e_q16_l66", "K60E Q16 L66", True, False, 16, False, None, 16, ("0.66", "0.75"), FIT, False),
    ("k60e_spr", "K60E Sprites CPU/PPA", True, False, 16, False, None, 16, None, FIT, True),
)


def prepare(engine, work, variant):
    """a copy of the engine checkout with sdk/'s e3d in it, the game changed for one app"""
    name, label, dither, aa, sides, hd, sram, tile, light, scale, spr = variant
    shutil.copytree(engine, work, ignore=shutil.ignore_patterns(".git", "build"))
    for part in ("include", "src"):
        shutil.rmtree(work / "e3d" / part)
        shutil.copytree(SDK / "e3d" / part, work / "e3d" / part)
    if sram is not None:   # the primitives' chunks one thread may keep in internal SRAM
        r = work / "e3d" / "src" / "e3d_render.c"
        r.write_text(replace(r.read_text(), "#define E3D_SRAM_CHUNKS 14", f"#define E3D_SRAM_CHUNKS {sram}"))
    if tile != 16:   # rows a band: two tiles of 8 rows leave 36 KB of SRAM to the primitives
        r = work / "e3d" / "src" / "e3d_render.c"
        r.write_text(replace(r.read_text(), "#define TILE_H  16", f"#define TILE_H  {tile}"))
    game = work / "game" / "spacekarting"
    if sides:
        rounded(game, sides)
    if light:
        lighting(game, *light)
    quality(game, dither, aa)
    bench_main(game, name, label, scale)
    if spr:
        sprites(game, name)
    if hd:
        highres(game)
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
