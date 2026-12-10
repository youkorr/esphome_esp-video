#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Gil's Space Karting, built on the improved e3d of sdk/, in three apps that
install beside the original (their own id, name and data folder):

  karting_e3d_off    the improved engine with dithering and edge smoothing off:
                     the same picture as before, the reference for FPS
  karting_e3d_on     dithering and edge smoothing on, the game unchanged
  karting_e3d_round  the same, with the rounder kart and smoother walls

The game's own files are never edited in place: each app is built from a
disposable copy of a clean engine checkout at the revision sdk/ pins.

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
SDK = HERE / "sdk"
OUT = HERE / "build" / "SDcard" / "apps"


def replace(s, old, new):
    n = s.count(old)
    if n != 1:
        raise SystemExit(f"Unexpected source: found {n} times: {old[:100]!r}")
    return s.replace(old, new, 1)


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


def rounded(game):
    """the rounder kart and smoother walls: same colours, collisions and track"""
    gfx, kart, track, render = (game / f for f in ("gfx.c", "kart.c", "track.c", "render.c"))
    s = gfx.read_text()
    s = replace(s, "#define RMAX_K 10", "#define RMAX_K 24")
    s = replace(s, "#define RMAX_S 8", "#define RMAX_S 16")
    gfx.write_text(s)
    s = kart.read_text()
    # the tub: the same 6 stations plus one on a curve between each pair, 24 sides
    s = replace(s, "b_round(xs, rs, yc, 6, 8, 0.6f, d->body",
                "float fx[11], fr[11], fy[11];\n        smooth_profile(xs, rs, yc, 6, fx, fr, fy);\n"
                "        b_round(fx, fr, fy, 11, 24, 0.6f, d->body")
    s = replace(s, "/* ── Models: nose along +x, y up, z to the right ─────────────────────────── */", SMOOTH_PROFILE)
    # the pods and the flame share an anchor up to their colour
    s = replace(s, "b_round(xs, rs, yc, 3, 6, 1.f, d->dark", "b_round(xs, rs, yc, 3, 16, 1.f, d->dark")
    s = replace(s, "b_round(xs, rs, yc, 3, 6, 1.f, 0xFFFFFF", "b_round(xs, rs, yc, 3, 12, 1.f, 0xFFFFFF")
    s = replace(s, "b_round(xs, rs, yc, 2, 6, 1.f", "b_round(xs, rs, yc, 2, 16, 1.f")
    s = replace(s, "0.3f, 8, 5, d->helmet", "0.3f, 16, 10, d->helmet")
    s = replace(s, "return b_bake(35.f);", "return b_bake(52.f);")
    kart.write_text(s)
    s = track.read_text()
    s = replace(s, "0.92f + 0.12f * (hn(j0 + i * step, rows[k] + 20, s)", "0.98f + 0.04f * (hn(j0 + i * step, rows[k] + 20, s)")
    s = replace(s, "b_bake(kind == CK_OPEN ? 48.f : 20.f)", "b_bake(kind == CK_OPEN ? 65.f : 62.f)")
    s = replace(s, "float sh = ((j0 + i) & 1) ? 0.92f : 1.04f;", "float sh = ((j0 + i) & 1) ? 0.97f : 1.02f;")
    s = replace(s, "#define NEAR_D 96.f", "#define NEAR_D 144.f")
    track.write_text(s)
    render.write_text(replace(render.read_text(), "ahead < 110.f", "ahead < 160.f"))


def quality_off(game):
    """the improved engine with its two passes off: the original picture"""
    p = game / "render.c"
    p.write_text(replace(p.read_text(), "    par->fog_keep_bg = true;",
                         "    par->fog_keep_bg = true;\n    par->dither = false;\n    par->aa = 0;"))


def rename(game, name, label):
    """an app of its own beside Gil's: id, name, data folder and output name"""
    p = game / "main.c"
    s = p.read_text()
    s = replace(s, '.id = "giltal.spacekarting", .name = "Space Karting"',
                f'.id = "youkorr.{name}", .name = "{label}"')
    s = replace(s, '#define DATA_DIR "/sd/data/spacekarting"', f'#define DATA_DIR "/sd/data/{name}"')
    p.write_text(s)
    p = game / "build.py"
    p.write_text(replace(p.read_text(), 'papp_common.build("spacekarting"', f'papp_common.build("{name}"'))


VARIANTS = (("karting_e3d_off", "Karting e3d OFF", quality_off),
            ("karting_e3d_on", "Karting e3d ON", None),
            ("karting_e3d_round", "Karting e3d ROUND", rounded))


def prepare(engine, work, name, label, change):
    """a copy of the engine checkout with sdk/'s e3d in it, the game changed for one app"""
    shutil.copytree(engine, work, ignore=shutil.ignore_patterns(".git", "build"))
    for part in ("include", "src"):
        shutil.rmtree(work / "e3d" / part)
        shutil.copytree(SDK / "e3d" / part, work / "e3d" / part)
    game = work / "game" / "spacekarting"
    if change:
        change(game)
    rename(game, name, label)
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
        for name, label, change in VARIANTS:
            prepare(engine, a.prepare_only / name, name, label, change)
            print("Prepared " + name)
        return
    if not a.launcher:
        raise SystemExit("--launcher is needed to build")
    env = dict(os.environ, PAPP_LAUNCHER=str(a.launcher.resolve()))
    for name, label, change in VARIANTS:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "engine"
            game = prepare(engine, work, name, label, change)
            subprocess.run([sys.executable, str(game / "build.py")], env=env, check=True)
            dest = OUT / name
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work / "build" / name / (name + ".papp"), dest)
            shutil.copy2(game / "icon.png", dest)
        print("Built " + name, flush=True)


if __name__ == "__main__":
    main()
