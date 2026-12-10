#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The sprite demo's pictures: drawn here as PNGs (one for each format, alpha
included), then made into C headers by tools/make_sprite.py exactly as a game
would. The headers are kept in the repository so the demo builds without
Pillow; run this again after changing a picture.

  python make_assets.py            writes assets/*.png and assets/*.h
"""
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = HERE / "assets"
TOOL = HERE.parents[1] / "tools" / "make_sprite.py"


def icon():
    """black and white: a kart seen from above, 24x24, drawn in any colour"""
    im = Image.new("1", (24, 24), 0)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((7, 2, 16, 21), 3, fill=1)
    for y in (4, 15):
        d.rectangle((2, y, 5, y + 4), fill=1)
        d.rectangle((18, y, 21, y + 4), fill=1)
    d.rectangle((10, 8, 13, 12), fill=0)
    return im.convert("RGB")


def mono_with_holes(im):
    """white where drawn, transparent elsewhere"""
    get = getattr(im, "get_flattened_data", im.getdata)
    px = [(255, 255, 255, 255) if p[0] else (0, 0, 0, 0) for p in get()]
    out = Image.new("RGBA", im.size)
    out.putdata(px)
    return out


def kart_sheet():
    """256 colours: four frames of a pixel-art kart, 32x24 each, the flame growing"""
    body, dark, glass, wheel = (230, 70, 40), (120, 30, 20), (120, 200, 240), (30, 30, 36)
    sheet = Image.new("RGBA", (128, 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(sheet)
    for f in range(4):
        x = f * 32
        d.rectangle((x + 6, 8, x + 25, 17), fill=body)
        d.rectangle((x + 6, 15, x + 25, 17), fill=dark)
        d.polygon([(x + 25, 9), (x + 31, 13), (x + 25, 17)], fill=body)
        d.rectangle((x + 12, 4, x + 19, 9), fill=glass)
        for wx in (x + 8, x + 21):
            d.ellipse((wx - 3, 15, wx + 3, 21), fill=wheel)
            d.point((wx + (f % 2) * 2 - 1, 18), fill=(160, 160, 170))
        flame = 2 + f * 2
        for i in range(flame):
            c = (255, 220 - i * 18, 40 + i * 5)
            d.line((x + 5 - i, 11, x + 5 - i, 14), fill=c)
    return sheet


def photo():
    """RGB565: a sunset with thousands of colours, opaque"""
    w, h = 120, 80
    im = Image.new("RGB", (w, h))
    px = []
    for y in range(h):
        for x in range(w):
            t = y / (h - 1)
            sky = (int(250 - 120 * t), int(120 + 60 * (1 - t) * (x / w)), int(90 + 140 * t))
            sun = max(0.0, 1 - (((x - 80) ** 2 + (y - 50) ** 2) ** 0.5) / 22)
            px.append(tuple(min(255, int(c + 200 * sun * k)) for c, k in zip(sky, (1, 0.8, 0.2))))
    im.putdata(px)
    d = ImageDraw.Draw(im)
    d.polygon([(0, h), (30, 52), (55, 66), (85, 45), (120, 62), (120, h)], fill=(40, 30, 60))
    return im


def orb():
    """RGB565 and alpha: a glowing ball whose edge fades into what is underneath"""
    n = 48
    im = Image.new("RGBA", (n, n))
    px = []
    for y in range(n):
        for x in range(n):
            r = (((x - 23.5) ** 2 + (y - 23.5) ** 2) ** 0.5) / 24
            a = 255 if r < 0.45 else int(255 * max(0.0, 1 - (r - 0.45) / 0.55) ** 2)
            hot = max(0.0, 1 - r / 0.45)
            px.append((int(80 + 175 * hot), int(200 + 55 * hot), 255, a))
    im.putdata(px)
    return im


def main():
    OUT.mkdir(exist_ok=True)
    pictures = {"icon_mono": mono_with_holes(icon()), "kart_pal8": kart_sheet(),
                "photo_rgb565": photo(), "orb_rgba": orb()}
    for name, im in pictures.items():
        png = OUT / f"{name}.png"
        im.save(png)
        subprocess.run([sys.executable, str(TOOL), str(png), "-o", str(OUT / f"{name}.h")], check=True)


if __name__ == "__main__":
    main()
