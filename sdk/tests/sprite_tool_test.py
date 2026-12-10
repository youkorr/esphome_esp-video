#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""tools/make_sprite.py end to end: pictures made here -> the tool -> e3d_sprite_draw
(the C of the SDK, through sprite_render) -> compared with the picture itself.

  python sprite_tool_test.py PATH/TO/sprite_render
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import make_sprite as ms  # noqa: E402

RENDER = sys.argv[1]
fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    fails += not ok


def drawn(path, w, h, bg=(0, 0, 0)):
    """the sprite as the SDK's C draws it at (0, 0) over bg"""
    raw = subprocess.run([RENDER, str(path), str(w), str(h), "0", "0", f"{ms.to565(*bg):04x}"],
                         check=True, capture_output=True).stdout
    return [ms.from565(c) for c in struct.unpack(f"<{w * h}H", raw)]


def expected(img, bg=(0, 0, 0)):
    """the picture over bg, in plain arithmetic, then through RGB565"""
    out = []
    for r, g, b, a in ms.pixels(img.convert("RGBA")):
        c = tuple(round((x * a + y * (255 - a)) / 255) for x, y in zip((r, g, b), bg))
        out.append(ms.from565(ms.to565(*c)))
    return out


def worst(a, b):
    return max(abs(x - y) for p, q in zip(a, b) for x, y in zip(p, q))


tmp = Path(tempfile.mkdtemp())

# a black and white icon: two colours, no alpha
mono = Image.new("RGB", (37, 9), (0, 0, 0))
ImageDraw.Draw(mono).rectangle((3, 2, 30, 6), fill=(255, 255, 255))
# a one-colour glyph on transparency
glyph = Image.new("RGBA", (13, 13), (0, 0, 0, 0))
ImageDraw.Draw(glyph).ellipse((1, 1, 11, 11), fill=(255, 200, 0, 255))
# a few colours with transparent holes
pal = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
d = ImageDraw.Draw(pal)
for i in range(12):
    d.rectangle((i * 3, 2, i * 3 + 2, 17), fill=(i * 20, 255 - i * 20, 128, 255))
# a photo-like gradient: thousands of colours, opaque
grad = Image.new("RGB", (64, 32))
grad.putdata([(x * 4, y * 8, (x * y) & 255) for y in range(32) for x in range(64)])
# soft alpha: a glow
glow = Image.new("RGBA", (32, 32))
glow.putdata([(80, 160, 255, max(0, 255 - int(((x - 16) ** 2 + (y - 16) ** 2) ** 0.5 * 16))) for y in range(32) for x in range(32)])

cases = [("mono", mono, ms.MONO, 0), ("glyph", glyph, ms.MONO, 0), ("pal", pal, ms.PAL8, 0),
         ("grad", grad, ms.RGB565, 0), ("glow", glow, ms.RGBA, 9)]
for name, img, want, tol in cases:
    png = tmp / f"{name}.png"
    img.save(png)
    out = tmp / f"{name}.e3ds"
    subprocess.run([sys.executable, str(HERE.parent / "tools" / "make_sprite.py"), str(png), "-o", str(out)],
                   check=True, capture_output=True)
    blob = out.read_bytes()
    check(blob[5] == want, f"{name}: chosen as {['', 'mono', 'pal8', 'rgb565', 'rgba'][blob[5]]}")
    w, h = img.size
    for bg in ((0, 0, 0), (40, 90, 200)):
        got = drawn(out, w, h, bg)
        check(got == ms.pixels(ms.render(blob, bg)), f"{name}: the C draws what --preview shows, over {bg}")
        e = worst(got, expected(img, bg))
        check(e <= tol, f"{name}: as the picture within {tol} a channel over {bg} (worst {e})")

# forced formats and the C header
png = tmp / "grad.png"
out = tmp / "grad_pal.e3ds"
subprocess.run([sys.executable, str(HERE.parent / "tools" / "make_sprite.py"), str(png), "-o", str(out),
                "--format", "pal8"], check=True, capture_output=True)
blob = out.read_bytes()
check(blob[5] == ms.PAL8 and struct.unpack_from("<H", blob, 18)[0] <= 256, "a photo forced to 256 colours")
h = tmp / "glow.h"
subprocess.run([sys.executable, str(HERE.parent / "tools" / "make_sprite.py"), str(tmp / "glow.png"), "-o", str(h)],
               check=True, capture_output=True)
text = h.read_text()
data = bytes(int(v, 16) for v in __import__("re").findall(r"0x([0-9a-f]{2})", text.split("{", 1)[1]))
check(data == (tmp / "glow.e3ds").read_bytes(), "the C header holds the same bytes as the file")
check("aligned(4)" in text and "static const uint8_t glow[" in text, "the C header's array is aligned and named")

print("sprite tool test", "FAILED" if fails else "ok")
sys.exit(1 if fails else 0)
