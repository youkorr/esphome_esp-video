/*
 * SPDX-License-Identifier: MIT
 * e3d sprites: 2D pictures drawn onto an RGB565 frame (a HUD, a menu, a title
 * screen, a 2D game), in the four formats Gil asked for:
 *
 *   E3D_SPRITE_MONO      1 bit a pixel: black and white, or any two colours;
 *                        with E3D_SPRITE_KEY the 0 bits are transparent
 *   E3D_SPRITE_PAL8      256 colours: one byte a pixel into a palette of RGB565;
 *                        with E3D_SPRITE_KEY the index `key` is transparent
 *   E3D_SPRITE_RGB565    the panel's own format, two bytes a pixel; with
 *                        E3D_SPRITE_KEY the colour `key` is transparent
 *   E3D_SPRITE_RGB565A8  RGB565 and one byte of alpha a pixel: a PNG with soft
 *                        edges or shadows, blended over what is underneath
 *
 * Sprites are made on a computer by tools/make_sprite.py, from a PNG (with its
 * alpha), into a .e3ds file to load from the SD card or a C header to build in.
 * Both are the same bytes, read in place by e3d_sprite_from_blob: nothing is
 * decoded or copied on the panel.
 *
 * A picture decoded on the panel instead (a PNG from the SD card, through any
 * decoder that gives RGBA) is made into a sprite once, when it is loaded, by
 * e3d_sprite_from_rgba: converted to the same formats, in PSRAM, then drawn like
 * the others. Nothing is decoded while drawing either way.
 */
#ifndef E3D_SPRITE_H
#define E3D_SPRITE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    E3D_SPRITE_MONO = 1,
    E3D_SPRITE_PAL8 = 2,
    E3D_SPRITE_RGB565 = 3,
    E3D_SPRITE_RGB565A8 = 4,
} e3d_sprite_format;

#define E3D_SPRITE_KEY 1   /* flags: MONO 0 bits, PAL8 index `key`, RGB565 colour `key` not drawn */

typedef struct {
    uint16_t w, h;
    uint8_t format;           /* e3d_sprite_format */
    uint8_t flags;            /* E3D_SPRITE_KEY */
    uint16_t key;             /* PAL8: transparent index; RGB565: transparent colour */
    uint16_t fg, bg;          /* MONO: the colours of 1 and 0 bits */
    uint16_t ncolors;         /* PAL8: entries in palette, 1..256 */
    const uint16_t *palette;  /* PAL8: RGB565 */
    const void *pixels;       /* MONO: rows of (w+7)/8 bytes, first pixel in the top bit;
                                 PAL8: w*h bytes; RGB565, RGB565A8: w*h uint16_t */
    const uint8_t *alpha;     /* RGB565A8: w*h bytes, 0 transparent .. 255 opaque */
    void *owned;              /* e3d_sprite_from_rgba's memory; NULL for a blob */
} e3d_sprite;

/* The .e3ds layout, little-endian, 24 bytes of header:
 *   0  "E3DS"   4 version (1)   5 format   6 flags   7 0
 *   8  w   10 h   12 key   14 fg   16 bg   18 ncolors   20 0 (4 bytes)
 *   24 palette (ncolors x 2 bytes, PAL8 only), then the pixels, then the alpha.
 * The blob must be 2-byte aligned (tools/make_sprite.py aligns C arrays to 4). */
#define E3D_SPRITE_HEADER 24

/* Points s into blob (no copy: blob must outlive s). False, and s untouched,
 * when blob is not a sprite this version reads, or is shorter than it says. */
bool e3d_sprite_from_blob(e3d_sprite *s, const void *blob, size_t n);

/* Makes s from RGBA pixels decoded elsewhere (4 bytes a pixel: red, green, blue,
 * alpha; rows `stride` bytes apart, 0 for w * 4), as a PNG decoder gives them.
 * format 0 picks the smallest format that keeps the picture exact, by the same
 * rules and to the same result as tools/make_sprite.py: MONO for two colours or
 * one and transparency, PAL8 for up to 256 colours, RGB565A8 for soft alpha or
 * more colours with transparency, RGB565 otherwise. A format can be asked for;
 * PAL8 from more than 256 colours is refused (the tool quantizes, this does not).
 * Alpha under 128 is transparent in the keyed formats. The pixels are converted
 * once into one block of PSRAM, which e3d_sprite_free gives back; rgba is not
 * kept. False, and s untouched, when it cannot be done. */
bool e3d_sprite_from_rgba(e3d_sprite *s, const uint8_t *rgba, int w, int h, int stride, int format);

/* Gives back what e3d_sprite_from_rgba took; nothing for a blob. s is emptied. */
void e3d_sprite_free(e3d_sprite *s);

/* Draws s with its top-left corner at (x, y) of a w x h RGB565 frame whose
 * rows are stride pixels apart. Clipped to the frame on every side. */
void e3d_sprite_draw(uint16_t *pixels, int stride, int w, int h, int x, int y, const e3d_sprite *s);

/* The same with every drawn pixel of a MONO sprite in `color` instead of fg:
 * one font or icon sheet in any colour. Other formats draw as e3d_sprite_draw. */
void e3d_sprite_draw_tinted(uint16_t *pixels, int stride, int w, int h, int x, int y,
                            const e3d_sprite *s, uint16_t color);

/* A rectangle of the sprite only (sx, sy, sw, sh): one frame of a sprite sheet. */
void e3d_sprite_draw_part(uint16_t *pixels, int stride, int w, int h, int x, int y,
                          const e3d_sprite *s, int sx, int sy, int sw, int sh);

/* Both: a part, and a MONO sprite in `tint` (-1: its own fg). */
void e3d_sprite_draw_part_tinted(uint16_t *pixels, int stride, int w, int h, int x, int y,
                                 const e3d_sprite *s, int sx, int sy, int sw, int sh, int32_t tint);

/* Sprites drawn by the renderer itself, between e3d_begin and e3d_end. Each band of
 * the frame is drawn in internal SRAM before it is copied out; queued sprites are
 * drawn into the band there, by whichever core drew it, so both cores share them and
 * every read and write of a blend is SRAM rather than PSRAM. They land on top of the
 * 3D and under anything drawn after e3d_end (the HUD), in the 3D target's own
 * coordinates, in the order queued. The sprite is borrowed until e3d_end. False when
 * E3D_SPRITE_QUEUE are already queued this frame, or outside a frame: draw it after
 * e3d_end with e3d_sprite_draw then. */
#define E3D_SPRITE_QUEUE 256
struct e3d;
bool e3d_sprite_queue(struct e3d *e, int x, int y, const e3d_sprite *s);
/* a part (sw 0: all of it) and a tint (-1: none), as e3d_sprite_draw_part_tinted */
bool e3d_sprite_queue_part(struct e3d *e, int x, int y, const e3d_sprite *s,
                           int sx, int sy, int sw, int sh, int32_t tint);

#ifdef __cplusplus
}
#endif

#endif
