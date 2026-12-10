#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make e3d sprites (include/e3d_sprite.h) from pictures: PNG with or without
alpha, or anything Pillow opens.

  python make_sprite.py kart.png -o kart.e3ds          a file to load from the SD card
  python make_sprite.py kart.png -o kart.h             a C header to build into the app
  python make_sprite.py logo.png -o logo.h --format mono
  python make_sprite.py tiles.png -o tiles.e3ds --preview tiles_panel.png

The format is chosen from the picture unless --format says otherwise:

  mono      two colours, or one and transparency      1 bit a pixel
  pal8      256 colours or fewer (and transparency)   1 byte a pixel + palette
  rgb565    more colours, no transparency             2 bytes a pixel
  rgba      soft alpha (edges, shadows, glows), or more than 256 colours
            with transparency                         3 bytes a pixel

A pixel whose alpha is under --threshold (128) counts as transparent in the
keyed formats. --preview writes the sprite as the panel will draw it (over
--preview-bg), which is the way to see what RGB565 and a palette do to it
before copying it to a card. Needs Pillow (pip install pillow).
"""
import argparse
import re
import struct
import sys
from pathlib import Path

from PIL import Image

MONO, PAL8, RGB565, RGBA = 1, 2, 3, 4
NAMES = {"mono": MONO, "pal8": PAL8, "rgb565": RGB565, "rgba": RGBA}
KEY = 1


def pixels(im):
    """the pixels of a Pillow image as a list (getdata is going in Pillow 14)"""
    get = getattr(im, "get_flattened_data", None)
    return list(get() if get else im.getdata())


def to565(r, g, b):
    """rounded, not truncated: a mid grey stays mid grey"""
    r5 = min(31, (r * 31 + 127) // 255)
    g6 = min(63, (g * 63 + 127) // 255)
    b5 = min(31, (b * 31 + 127) // 255)
    return r5 << 11 | g6 << 5 | b5


def from565(c):
    r, g, b = c >> 11, (c >> 5) & 63, c & 31
    return (r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31


def luma(c):
    """brightness, in whole numbers so e3d_sprite_from_rgba gets the same; ties by colour"""
    return (299 * c[0] + 587 * c[1] + 114 * c[2], tuple(c))


def header(fmt, flags, w, h, key=0, fg=0, bg=0, ncolors=0):
    return b"E3DS" + struct.pack("<BBBBHHHHHHI", 1, fmt, flags, 0, w, h, key, fg, bg, ncolors, 0)


def make(img, fmt=None, threshold=128, fg=None, bg=None, dither=False):
    """the .e3ds bytes of img, and the format chosen"""
    im = img.convert("RGBA")
    w, h = im.size
    if w < 1 or h < 1 or w > 65535 or h > 65535:
        raise SystemExit(f"{w}x{h}: a sprite is 1 to 65535 pixels a side")
    px = pixels(im)
    alphas = {a for _, _, _, a in px}
    soft = any(0 < a < 255 for a in alphas)
    holes = any(a < threshold for a in alphas)
    opaque = {(r, g, b) for r, g, b, a in px if a >= threshold}
    if fmt is None:
        if soft:
            fmt = RGBA
        elif len(opaque) <= 1 or (len(opaque) == 2 and not holes):
            fmt = MONO
        elif len(opaque) + holes <= 256:
            fmt = PAL8
        else:
            fmt = RGBA if holes else RGB565

    if fmt == RGBA:
        out = bytearray(header(RGBA, 0, w, h))
        out += struct.pack(f"<{w * h}H", *(to565(r, g, b) for r, g, b, _ in px))
        out += bytes(a for *_, a in px)
        return bytes(out), fmt

    if fmt == RGB565:
        if not holes:
            return header(RGB565, 0, w, h) + struct.pack(f"<{w * h}H", *(to565(r, g, b) for r, g, b, _ in px)), fmt
        used = {to565(*c) for c in opaque}
        key = next(c for c in (0xF81F, 0x07E0, 0x001F, 0xFFE0) + tuple(range(65536)) if c not in used)
        data = [key if a < threshold else to565(r, g, b) for r, g, b, a in px]
        return header(RGB565, KEY, w, h, key=key) + struct.pack(f"<{w * h}H", *data), fmt

    if fmt == MONO:
        colors = sorted(opaque, key=luma)
        if fg is None:
            fg = colors[-1] if colors else (255, 255, 255)
        if bg is None:
            bg = colors[0] if len(colors) > 1 and not holes else (0, 0, 0)
        # a pixel is "1" where it is nearer fg than bg (with more than two colours, the
        # nearer of the brightest and the darkest unless --fg and --bg say otherwise)
        def near_fg(c):
            return sum((c[i] - fg[i]) ** 2 for i in range(3)) <= sum((c[i] - bg[i]) ** 2 for i in range(3))
        bits = bytearray()
        for y in range(h):
            row = bytearray((w + 7) // 8)
            for x in range(w):
                r, g, b, a = px[y * w + x]
                on = a >= threshold and near_fg((r, g, b))
                if on:
                    row[x >> 3] |= 0x80 >> (x & 7)
            bits += row
        return header(MONO, KEY if holes else 0, w, h, fg=to565(*fg), bg=to565(*bg)) + bytes(bits), fmt

    # PAL8
    room = 256 - (1 if holes else 0)
    if len(opaque) <= room:
        pal = sorted(opaque)
        index = {c: i for i, c in enumerate(pal)}
        idx = [index[(r, g, b)] if a >= threshold else len(pal) for r, g, b, a in px]
    else:
        rgb = Image.new("RGB", (w, h))
        rgb.putdata([(r, g, b) for r, g, b, _ in px])
        q = rgb.quantize(colors=room, dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE)
        flat = q.getpalette()[:3 * room]
        pal = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        qi = pixels(q)
        idx = [qi[i] if px[i][3] >= threshold else len(pal) for i in range(w * h)]
    key = len(pal)
    pal565 = [to565(*c) for c in pal] + ([0] if holes else [])
    return (header(PAL8, KEY if holes else 0, w, h, key=key if holes else 0, ncolors=len(pal565))
            + struct.pack(f"<{len(pal565)}H", *pal565) + bytes(idx)), fmt


def render(blob, under=(0, 0, 0)):
    """the sprite as the panel draws it over a plain colour, as a Pillow RGB image:
    the same arithmetic as e3d_sprite_draw (src/e3d_sprite_impl.h)"""
    fmt, flags = blob[5], blob[6]
    w, h, key, fg, bg, nc = struct.unpack_from("<HHHHHH", blob, 8)
    base = to565(*under)
    out = [base] * (w * h)
    at = 24
    if fmt == MONO:
        stride = (w + 7) // 8
        for y in range(h):
            for x in range(w):
                if blob[at + y * stride + (x >> 3)] & (0x80 >> (x & 7)):
                    out[y * w + x] = fg
                elif not flags & KEY:
                    out[y * w + x] = bg
    elif fmt == PAL8:
        pal = struct.unpack_from(f"<{nc}H", blob, at)
        at += 2 * nc
        for i in range(w * h):
            v = blob[at + i]
            if not (flags & KEY and v == key) and v < nc:
                out[i] = pal[v]
    else:
        src = struct.unpack_from(f"<{w * h}H", blob, at)
        for i in range(w * h):
            if fmt == RGB565:
                if not (flags & KEY and src[i] == key):
                    out[i] = src[i]
            else:
                a = blob[at + 2 * w * h + i]
                if a == 255:
                    out[i] = src[i]
                elif a:
                    k = (a + 4) >> 3
                    s = (src[i] | src[i] << 16) & 0x07E0F81F
                    d = (out[i] | out[i] << 16) & 0x07E0F81F
                    r = ((s * k + d * (32 - k)) >> 5) & 0x07E0F81F
                    out[i] = (r | r >> 16) & 0xFFFF
    im = Image.new("RGB", (w, h))
    im.putdata([from565(c) for c in out])
    return im


def c_header(blob, name, source):
    lines = [f"/* {name}: made by make_sprite.py from {source}. Use:", f" *   e3d_sprite s; e3d_sprite_from_blob(&s, {name}, sizeof {name});",
             " */", "#pragma once", "#include <stdint.h>", "",
             f"static const uint8_t {name}[{len(blob)}] __attribute__((aligned(4))) = {{"]
    for i in range(0, len(blob), 16):
        lines.append("    " + ", ".join(f"0x{b:02x}" for b in blob[i:i + 16]) + ",")
    lines.append("};")
    return "\n".join(lines) + "\n"


def colour(text):
    t = text.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", t):
        raise argparse.ArgumentTypeError(f"{text}: a colour is RRGGBB, as ffffff")
    return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("picture", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True, help=".e3ds for a file, .h for a C header")
    ap.add_argument("--format", choices=["auto", *NAMES], default="auto")
    ap.add_argument("--threshold", type=int, default=128, help="alpha under which a pixel is transparent (keyed formats)")
    ap.add_argument("--fg", type=colour, help="mono: the colour of the drawn pixels (RRGGBB)")
    ap.add_argument("--bg", type=colour, help="mono: the colour of the others, when not transparent")
    ap.add_argument("--dither", action="store_true", help="pal8 from more than 256 colours: Floyd-Steinberg")
    ap.add_argument("--name", help="C name of the array (default: from the file name)")
    ap.add_argument("--preview", type=Path, help="write the sprite as the panel draws it, as a PNG")
    ap.add_argument("--preview-bg", type=colour, default=(0, 0, 0))
    a = ap.parse_args()
    blob, fmt = make(Image.open(a.picture), None if a.format == "auto" else NAMES[a.format],
                     a.threshold, a.fg, a.bg, a.dither)
    if a.out.suffix.lower() == ".h":
        name = a.name or re.sub(r"\W", "_", a.out.stem)
        if name[0].isdigit():
            name = "_" + name
        a.out.write_text(c_header(blob, name, a.picture.name))
    else:
        a.out.write_bytes(blob)
    if a.preview:
        render(blob, a.preview_bg).save(a.preview)
    w, h = struct.unpack_from("<HH", blob, 8)
    kind = {v: k for k, v in NAMES.items()}[fmt]
    print(f"{a.picture.name}: {w}x{h} {kind}, {len(blob)} bytes -> {a.out}")


if __name__ == "__main__":
    sys.exit(main())
