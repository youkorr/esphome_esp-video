# C API quick start

The public engine API is e3d/include/e3d.h. It retains e3d names and existing geometry calls. Create a renderer with e3d_create(width,height,1 or 2), create/finalize meshes with e3d_mesh_create/e3d_mesh_finish, and initialize objects with e3d_object_init. Compose matrices T*R*S explicitly; the move/scale/rotate calls each construct a matrix. Camera looks along +X, +Y up, +Z right.

```c
static const uint16_t pixels[4]={0xf800,0x07e0,0x001f,0xffff};
static const uint8_t uv[4][2]={{0,0},{255,0},{255,255},{0,255}};
e3d_material mat={.pixels={pixels},.width=2,.height=2,
                   .levels=1,.filter=E3D_FILTER_BILINEAR,.emission=0};
/* mesh is an already finalized 4-vertex mesh with white triangle colors */
e3d_object obj;
e3d_object_init(&obj,mesh);
e3d_material_set(engine,0,&mat);
e3d_object_set_material(&obj,0,uv,4);
e3d_begin(engine,framebuffer,stride_pixels);
e3d_draw(engine,&obj);
e3d_end(engine);
```

- Eight material slots per renderer. The descriptor is copied; texture pointers and UV arrays are borrowed and must remain alive and immutable until the frame ends. Do not mutate meshes or textures while workers are drawing.
- Material slots are set only between frames. Passing NULL to e3d_material_set clears a slot; passing NULL UV to e3d_object_set_material disables the object's selection.
- Texture format RGB565, 1..256 pixels in each dimension, tightly packed, up to four levels. Caller supplies every level; dimensions halve by right shift, clamped to 1. No automatic mip generation. UV bytes 0..255 map to texture edges; duplicate vertices for seams. Nearest/bilinear selectable per material.
- Mip selection is a conservative projected-edge heuristic per triangle, not exact per-fragment LOD. Texture coordinates are perspective-correct in the fast projected path. Near/guard-band-clipped triangles fall back to Gouraud in this preview. Floor, flat and wire modes retain original behavior.
- Lighting is Gouraud-derived luminance modulating RGB565; emission sets a minimum luminance, not physically based light or bloom. Set triangle colors white for neutral texture colors. E3D_UNLIT can be used with white mesh colors for full-bright materials.
- The 36-byte primitive layout is retained; texture modes carry two UV bytes and luminance per corner plus slot/LOD encoded in mode.
- Legacy E3D_TEXTURED is the R13 fixed procedural-metal compatibility mode, not the general API. Use e3d_object_set_material for new code.
- Use p4g_target.h with your own backend callbacks; p4g_papp.h implements a two-buffer PAPP surface. Borrow writable pixels only between p4g_begin and p4g_end; submit invalidates the borrow. Do not write to submitted buffers. The compositor performs scale/rotation through its existing PPA path. Zero intermediate copies does not mean zero memory traffic: e3d still copies raster tiles to the target, and PPA writes panel buffers.

## Picture quality, on for every game

Two settings in `e3d_params`: dithering on by default, edge smoothing off by default:

- `dither` (default `true`): smooth shading and floors are packed to RGB565 through a fixed 4x4 ordered pattern, so a gradient keeps its in-between shades instead of falling into bands of 8 (red, blue) and 4 (green). Fixed in screen space: a still picture does not shimmer. Flat-coloured triangles, lines and textures are unchanged. Spans that cannot reach full white skip the per-pixel clamps.
- `aa` (default `0`; measured on a Waveshare 7B at 320x240 it cost 14.7 ms of CPU a frame and roughly doubled the raster time, so turn it on only where the frame rate allows): after the frame, each pixel is compared with its four neighbours, and on a stair step it is moved up to 3/8 of the way towards the neighbour across the edge (FXAA's sub-pixel idea). Straight edges, flat areas and the stride padding are never changed. It runs on each band in its internal-SRAM tile, on the core that drew it, and only the two rows at each band seam are done afterwards from the frame; the bands can be drawn in any order and give one picture. Thin one-pixel lines lose some brightness. The HUD is drawn after `e3d_end`, so text is not touched.
- `e3d_stats.t_aa_us` reports the edge pass as CPU time, both cores added; it is included in `t_raster_us`. Set `aa = 0` or `dither = false` to compare or to win the time back.

Single producer controls begin/draw/end and material registration. The upstream engine may use two internal worker threads. Destroy renderer before freeing assets if unsure about active frame lifetime. No API/ABI stability guarantee at preview stage.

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

Whether it is faster is what the board says. Each blit goes through the Launcher's
lock and the PPA driver, and waits for the PPA, so many small sprites may cost
more than the CPU drawing them; a large, scaled or turned one is where the PPA
should win. Two apps measure it on a real game, with 18 sprites over the race
(6 orbs with soft edges, 4 karts from a PAL8 sheet, 8 tinted icons), drawn by
nobody, by the CPU and by the PPA in turn, 300 frames each
(`examples/sprite_bench/sprite_overlay.h`):

- `neon_r13_spr`, the ship of Neon R13: `/sd/neon_r13_spr_status.txt`
- `k60e_spr`, Gil's Space Karting (`build_karting.py`): `/sd/k60e_spr_status.txt`

Each status file gives, for `none`, `cpu` and `ppa`: frames, mean and worst frame
time, mean sprite time and frames a second; `ppa_errors` and
`ppa_fallback_frames` say if the PPA ever refused (its sprites are then drawn by
the CPU, so no frame is ever missing them).

The double buffer and the scaling to the panel are the Launcher's too: a
two-buffer surface is shown by a worker that waits for the flip and scales with
the PPA while the app draws its next frame. Nothing in the SDK repeats that.


## Rounder shapes and Neon Duel

`e3d_shape.h`: `e3d_mesh_subdivide(m, crease_deg)` makes a new mesh, every
triangle four (Loop subdivision), each point moved towards the smooth surface its
neighbours describe. Edges sharper than `crease_deg`, colour boundaries and open
edges stay sharp, and their corners do not move: a box stays exactly a box
(`tests/shape_test.c`). Done once when a model is loaded; four times the triangles.

`examples/neon_r13` built with `R13_DUEL=1` is **Neon Duel**: a new fighter, after a
dark angular concept (pointed hull, a large swept wing and a raised upper wing each
side, pods, antennas, orange light strips drawn unlit), races Gil's Space Karting kart
(his own model, built by his builder carried in `builder.inc`) down the R13 tunnel.
`neon_duel` draws the models as built, `neon_duel_smooth` subdivided once, to see
on the panel what subdivision buys and costs. On a computer at 400x240 the two look
almost alike: at that size the picture is set by the silhouettes and the pixels
more than by the triangle count.

## Silhouettes smoothed (`aa = 2`)

`e3d_params.aa = 2` smooths only the outlines: a pixel where the depth jumps
against a neighbour (an object against the background, or against something well
behind it) becomes the 1-2-1 weighted mean of its 3x3 neighbourhood, so the
stairs along an outline turn into in-between shades. Inside a surface the depth
barely moves and nothing is touched; on Neon Duel about 1.2 % of the frame is
filtered. It runs in each band while it is in internal SRAM, on the core that drew
it, and needs no luma pass over the frame (what made `aa = 1` cost 14.7 ms). Thin
parts one pixel wide (antennas) are softened too. `tests/silhouette_test.c` checks
that only outline pixels change and that one and two threads agree.
`neon_duel` alternates 300 frames without and 300 with; its CSV says which (`aa`)
and what it cost (`mean_aa_us`).
