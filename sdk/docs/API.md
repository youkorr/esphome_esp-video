# C API quick start

The public engine API is e3d/include/e3d.h. It retains e3d names and existing geometry calls. Create a renderer with e3d_create(width,height,1 or 2), create/finalize meshes with e3d_mesh_create/e3d_mesh_finish, and initialize objects with e3d_object_init. Compose matrices T*R*S explicitly; the move/scale/rotate calls each construct a matrix. Camera looks along +X, +Y up, +Z right.

```c
e3d_object obj;
e3d_object_init(&obj, mesh);          /* mesh: made by e3d_mesh_create + e3d_mesh_finish */
e3d_begin(engine, framebuffer, stride_pixels);
e3d_draw(engine, &obj);
e3d_end(engine);
```

`examples/hello/hello.h` is a whole frame in forty lines: a floor, three lit balls
and a sprite.

- Use p4g_target.h with your own backend callbacks; p4g_papp.h implements a two-buffer PAPP surface. Borrow writable pixels only between p4g_begin and p4g_end; submit invalidates the borrow. Do not write to submitted buffers. The compositor performs scale/rotation through its existing PPA path. Zero intermediate copies does not mean zero memory traffic: e3d still copies raster tiles to the target, and PPA writes panel buffers.

## Dithering and timing

- `e3d_params.dither` (default `false`): smooth shading and floors are packed to
  RGB565 through a fixed 4x4 ordered pattern, so a gradient keeps its in-between
  shades instead of falling into bands of 8 (red, blue) and 4 (green). Fixed in
  screen space: a still picture does not shimmer. Flat-coloured triangles and lines
  are unchanged. Off by default so a game keeps its look until it asks for it.
- Shading: each triangle is checked once for whether its colours can leave 0..255;
  when they cannot, its spans skip the per-pixel clamps. The picture is the same.
- `e3d_stats` adds where the frame goes: `t_geo_work_us` (all of the geometry, CPU
  time over both cores) and of it `t_geo_shadow_us`, `t_geo_xform_us` and
  `t_geo_light_us` (four clock reads an object); `prim_chunks`, `prim_chunks_sram`
  (the primitives' chunks used, and of them in internal SRAM) and `tile_bufs_psram`.
- Primitive chunks in internal SRAM: 8 a thread, as in the engine. A game may build
  with `-DE3D_SRAM_CHUNKS=n`; more was worth about 0.7 ms of geometry on Space
  Karting, and internal SRAM running short is what failed the Launcher's `sdio_write`.

Single producer controls begin/draw/end. The upstream engine may use two internal worker threads. Destroy renderer before freeing assets if unsure about active frame lifetime. No API/ABI stability guarantee at preview stage.

## Sprites

2D pictures over the frame (a HUD, a menu, a title, a 2D game), in `e3d_sprite.h`:

| Format | Bytes a pixel | For |
|---|---|---|
| `E3D_SPRITE_MONO` | 1/8 | black and white, or any two colours; icons and fonts, tinted at draw time |
| `E3D_SPRITE_PAL8` | 1 + a palette of up to 256 RGB565 | pixel art, most game sprites |
| `E3D_SPRITE_RGB565` | 2 | pictures with many colours, the panel's own format |
| `E3D_SPRITE_RGB565A8` | 3 | PNGs with soft alpha: anti-aliased edges, shadows, glows |

The first three can mark pixels transparent (`E3D_SPRITE_KEY`: 0 bits, one palette
index, one colour); the fourth blends each pixel by its alpha. Sprites are made on a
computer from PNGs (alpha included) by `tools/make_sprite.py`, which picks the
smallest format that keeps the picture exact, or the one `--format` names:

```sh
python tools/make_sprite.py kart.png -o kart.e3ds              # a file for the SD card
python tools/make_sprite.py kart.png -o kart.h                 # a C header to build in
python tools/make_sprite.py logo.png -o logo.h --format mono --fg ffffff
python tools/make_sprite.py photo.png -o photo.e3ds --format pal8 --dither
python tools/make_sprite.py kart.png -o kart.e3ds --preview kart_panel.png   # as the panel will draw it
```

On the panel nothing is decoded or copied: the file or the array is read in place.

```c
#include "e3d_sprite.h"
#include "kart.h"                          /* static const uint8_t kart[] */

e3d_sprite s;
if (e3d_sprite_from_blob(&s, kart, sizeof kart))     /* or bytes read from a .e3ds file */
    e3d_sprite_draw(fb, stride, W, H, x, y, &s);       /* after e3d_end, like the HUD */
e3d_sprite_draw_tinted(fb, stride, W, H, x, y, &icon, 0xF800);   /* a MONO sprite in red */
e3d_sprite_draw_part(fb, stride, W, H, x, y, &sheet, 16 * frame, 0, 16, 16);   /* a sheet */
```

A picture decoded on the panel (a PNG from the SD card through any decoder that
gives RGBA, such as a graphics library's loader) is made into a sprite once, when
it is loaded, and drawn like the others:

```c
e3d_sprite s;
if (e3d_sprite_from_rgba(&s, rgba, w, h, 0, 0)) {   /* stride 0: w * 4; format 0: chosen */
    free(rgba);                                        /* the sprite keeps nothing of it */
    e3d_sprite_draw(fb, stride, W, H, x, y, &s);
    e3d_sprite_free(&s);                               /* when the picture is no longer needed */
}
```

It picks the format by the same rules as the tool and makes the same sprite, pixel
for pixel (tests/sprite_tool_test.py checks it), in one block of PSRAM. A format
can be asked for, except 256 colours from a picture that has more: the tool
quantizes, this refuses rather than guess.

Drawing is clipped to the frame on every side. `e3d_sprite_from_blob` refuses a blob
that is not a sprite of this version, that is shorter than its header says, or that
is at an odd address. The `.e3ds` layout is in `e3d_sprite.h`. PNGs are not decoded
on the panel: the tool does it once, on the computer, where it costs nothing.

`examples/sprite_demo/` shows the four formats over a moving background on the
Launcher, with each format's drawing time on the panel, and writes
`/sd/sprite_demo.csv` after 600 frames (microseconds a frame and nanoseconds a
pixel, by format). Its pictures are drawn by `make_assets.py` and converted by the
tool; `python tools/build_papp.py --launcher DIR --only p4g_sprite_demo` builds it.

### Sprites drawn by the PPA

The Launcher (0.29.1 and later) already has a picture engine for sprites:
`papp_disp_blit` hands a picture to the P4's PPA, which blends it into the frame
with a colour key, alpha per pixel, one colour for an A8 mask, scaling, quarter
turns and mirroring. `p4g_ppa_sprite.h` draws e3d sprites through it. The PPA
reads by DMA, which cannot reach flash, so a sprite is converted once, when it is
loaded, into PSRAM it can read:

| e3d format | becomes | tinted | scaled, turned |
|---|---|---|---|
| RGB565 | RGB565, the same key | - | yes |
| RGB565A8 | ARGB8888 | - | yes |
| PAL8 | RGB565, keyed by a colour no palette entry draws | - | yes |
| MONO with `E3D_SPRITE_KEY` | A8 in one colour | yes | no (the PPA has no A8 scaling) |
| MONO without | RGB565 | - | yes |

```c
#include "p4g_ppa_sprite.h"

p4g_ppa_sprite orb;
p4g_ppa_sprite_make(&orb, &orb_sprite);              /* once, when it is loaded */
/* every frame, after e3d_end, between p4g_begin and p4g_end: */
if (p4g_papp_sprite_draw(&display, &orb, x, y, NULL))
    e3d_sprite_draw(fb, stride, W, H, x, y, &orb_sprite);   /* no PPA here: the CPU */
p4g_ppa_look big = { .scale = 512, .rotate = 1 };      /* twice the size, a quarter turn */
p4g_papp_sprite_draw(&display, &orb, x, y, &big);
p4g_ppa_sprite_free(&orb);
```

The PPA works in memory, beside the CPU's cache: draw with it after the CPU has
finished what is under it (e3d_end, the HUD), and draw with the CPU over it after.
It draws the same picture as the CPU, exactly for the keyed and opaque formats and
within two steps of RGB565 for blended alpha (the CPU blends in 32 levels, the PPA
in 256): `tests/sprite_ppa_test.c` checks it against a model of the PPA's blend.

Measured on a Waveshare 7B (chip rev 1.3) with 18 small sprites (up to 48x48)
over a race, `ppa_errors=0`: the CPU drew all 18 in 1.45 ms a frame, the PPA in
3.19 ms (Space Karting); 1.49 ms against 3.00 ms on another scene. Each blit costs
about 170 us whatever its size: the Launcher's lock, the PPA's setup and cache
work, and the wait, since the Launcher's blit waits for the PPA. So for small
sprites the CPU wins; the PPA is for large ones and for the scaling, turning and
mirroring the CPU path does not do.

### Sprites drawn by the renderer

The CPU path can be made cheaper still: `e3d_sprite_queue` hands a sprite to the
renderer between `e3d_begin` and `e3d_end`, and it is drawn into each band of the
frame while the band is still in internal SRAM, before the band is copied out, by
whichever core drew it. The work is shared by both cores and every read and write
of a blend is SRAM rather than PSRAM:

```c
e3d_begin(e, fb, stride);
/* ... e3d_draw ... */
e3d_sprite_queue(e, x, y, &orb);                                   /* x, y in the 3D target */
e3d_sprite_queue_part(e, x, y, &sheet, 32 * frame, 0, 32, 24, -1); /* a sheet's frame */
e3d_sprite_queue_part(e, x, y, &icon, 0, 0, 0, 0, 0xF800);         /* a MONO sprite in red */
e3d_end(e);                                                        /* drawn here */
```

The sprites land on top of the 3D (after the fog) and under whatever is drawn
after `e3d_end`, in the order queued, clipped to the 3D target. Up to
`E3D_SPRITE_QUEUE` (256) a frame; a sprite is borrowed until `e3d_end`. The picture
is exactly the one `e3d_sprite_draw` gives after `e3d_end`, with one thread or two
(`tests/sprite_overlay_test.c`).

`k60e_spr`, Gil's Space Karting built by `build_karting.py`, races with 18 sprites
over the 3D view, drawn by nobody, by the CPU after `e3d_end`, by the PPA and by
the renderer in turn, 300 frames each (`examples/sprite_bench/sprite_overlay.h`),
and writes `/sd/k60e_spr_status.txt`: for `none`, `cpu`, `ppa` and `tile`, frames,
mean and worst frame time and frames a second. The frame time against `none` is
what each costs. `ppa_errors` and `ppa_fallback_frames` say if the PPA ever refused
(its sprites are then drawn by the CPU, so no frame is ever missing them).

The double buffer and the scaling to the panel are the Launcher's too: a
two-buffer surface is shown by a worker that waits for the flip and scales with
the PPA while the app draws its next frame. Nothing in the SDK repeats that.

