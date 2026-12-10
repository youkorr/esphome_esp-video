/*
 * SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * e3d sprites drawn by the PPA, the P4's picture engine, through the Launcher's
 * papp_disp_blit (DISP v4, Launcher 0.29.1 and later), instead of by the CPU.
 *
 * The PPA reads a sprite by DMA, which cannot reach flash and wants its own
 * formats, so a sprite is converted ONCE, when it is loaded, into memory the
 * PPA can read (PAPP_MEM_LARGE | PAPP_MEM_DMA):
 *
 *   e3d format            PPA picture                      tint   scale/turn
 *   RGB565                RGB565 (+ colour key)            -      yes
 *   RGB565A8              ARGB8888, alpha per pixel        -      yes
 *   PAL8                  RGB565 (+ a colour key chosen    -      yes
 *                         outside the palette)
 *   MONO with KEY         A8: the 1 bits, in .color        yes    no (the PPA
 *                                                                  cannot scale A8)
 *   MONO without KEY      RGB565 (fg and bg)               -      yes
 *
 * Draw it with p4g_papp_sprite_draw after the CPU has finished drawing under it
 * (after e3d_end): the PPA works in memory, beside the CPU's cache. It returns
 * the Launcher's error, PAPP_E_UNSUPPORTED on a Launcher without blit; then draw
 * the e3d_sprite with the CPU as before.
 *
 * The conversion half (p4g_ppa_sprite_size / p4g_ppa_sprite_fill) needs no
 * Launcher, so it is tested on a computer: define P4G_PPA_NO_PAPP before
 * including this file to get that half alone.
 */
#ifndef P4G_PPA_SPRITE_H
#define P4G_PPA_SPRITE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "e3d_sprite.h"

/* The same numbers as PAPP_BLIT_RGB565 / _ARGB8888 / _A8 */
enum { P4G_PPA_RGB565 = 0, P4G_PPA_ARGB8888 = 1, P4G_PPA_A8 = 2 };

typedef struct {
    void *pixels;        /* converted, owned; NULL when empty */
    uint16_t w, h;
    uint8_t format;      /* P4G_PPA_* */
    bool colorkey;       /* RGB565: pixels of colour `key` are not drawn */
    uint16_t key;
    uint16_t color;      /* A8: the colour of the drawn pixels (a MONO sprite's fg) */
} p4g_ppa_sprite;

/* The PPA format an e3d sprite becomes, or -1 for one it cannot read. */
static inline int p4g_ppa_sprite_format(const e3d_sprite *s)
{
    if (!s || !s->pixels || !s->w || !s->h) return -1;
    switch (s->format) {
    case E3D_SPRITE_RGB565: case E3D_SPRITE_PAL8: return P4G_PPA_RGB565;
    case E3D_SPRITE_RGB565A8: return P4G_PPA_ARGB8888;
    case E3D_SPRITE_MONO: return (s->flags & E3D_SPRITE_KEY) ? P4G_PPA_A8 : P4G_PPA_RGB565;
    default: return -1;
    }
}

/* Bytes the converted picture takes, 0 when it cannot be converted. */
static inline size_t p4g_ppa_sprite_size(const e3d_sprite *s)
{
    int f = p4g_ppa_sprite_format(s);
    if (f < 0) return 0;
    size_t bpp = f == P4G_PPA_ARGB8888 ? 4 : f == P4G_PPA_A8 ? 1 : 2;
    return bpp * s->w * s->h;
}

/* A PAL8 colour key: a colour no palette entry draws. 0xF81F first, as
 * tools/make_sprite.py prefers; 257 tries always find one. */
static inline uint16_t p4g_ppa_free_colour(const e3d_sprite *s)
{
    static const uint16_t first[4] = { 0xF81F, 0x07E0, 0x001F, 0xFFE0 };
    for (int c = 0; c < 4 + 257; c++) {
        uint16_t k = c < 4 ? first[c] : (uint16_t)(c - 4);
        bool used = false;
        for (int i = 0; i < s->ncolors && !used; i++)
            if (i != (int)s->key || !(s->flags & E3D_SPRITE_KEY))
                used = s->palette[i] == k;
        if (!used) return k;
    }
    return 0xF81F;   /* not reached: 256 entries cannot use 257 colours */
}

/* Converts s into dst (p4g_ppa_sprite_size bytes) and describes it in o, whose
 * pixels is set to dst. False, o untouched, when s cannot be converted. */
static inline bool p4g_ppa_sprite_fill(p4g_ppa_sprite *o, void *dst, const e3d_sprite *s)
{
    int f = p4g_ppa_sprite_format(s);
    if (f < 0 || !o || !dst) return false;
    p4g_ppa_sprite t = { dst, s->w, s->h, (uint8_t)f, false, 0, 0 };
    size_t n = (size_t)s->w * s->h;
    bool key = (s->flags & E3D_SPRITE_KEY) != 0;
    switch (s->format) {
    case E3D_SPRITE_RGB565:
        memcpy(dst, s->pixels, 2 * n);
        t.colorkey = key;
        t.key = s->key;
        break;
    case E3D_SPRITE_RGB565A8: {
        const uint16_t *p = (const uint16_t *)s->pixels;
        uint32_t *d = (uint32_t *)dst;
        for (size_t i = 0; i < n; i++) {
            unsigned c = p[i], r = c >> 11, g = (c >> 5) & 63, b = c & 31;
            d[i] = (uint32_t)s->alpha[i] << 24 | (uint32_t)(r << 3 | r >> 2) << 16 |
                   (uint32_t)(g << 2 | g >> 4) << 8 | (b << 3 | b >> 2);
        }
        break;
    }
    case E3D_SPRITE_PAL8: {
        /* index `key`, and any index past the palette, are not drawn (as the CPU does) */
        bool holes = key;
        const uint8_t *p = (const uint8_t *)s->pixels;
        for (size_t i = 0; i < n && !holes; i++)
            holes = p[i] >= s->ncolors;
        uint16_t k = holes ? p4g_ppa_free_colour(s) : 0;
        uint16_t *d = (uint16_t *)dst;
        for (size_t i = 0; i < n; i++) {
            unsigned v = p[i];
            d[i] = (key && v == s->key) || v >= s->ncolors ? k : s->palette[v];
        }
        t.colorkey = holes;
        t.key = k;
        break;
    }
    case E3D_SPRITE_MONO: {
        const uint8_t *p = (const uint8_t *)s->pixels;
        int row = (s->w + 7) / 8;
        for (int y = 0; y < s->h; y++)
            for (int x = 0; x < s->w; x++) {
                bool on = (p[y * row + (x >> 3)] & (0x80 >> (x & 7))) != 0;
                size_t i = (size_t)y * s->w + x;
                if (key) ((uint8_t *)dst)[i] = on ? 255 : 0;
                else ((uint16_t *)dst)[i] = on ? s->fg : s->bg;
            }
        t.color = s->fg;
        break;
    }
    }
    *o = t;
    return true;
}

#ifndef P4G_PPA_NO_PAPP
#include "p4g_papp.h"

/* Converts s once into PSRAM the PPA can read. False when out of memory or
 * when s cannot be converted; o is then empty. */
static inline bool p4g_ppa_sprite_make(p4g_ppa_sprite *o, const e3d_sprite *s)
{
    if (!o) return false;
    *o = (p4g_ppa_sprite){0};
    size_t n = p4g_ppa_sprite_size(s);
    if (!n) return false;
    void *d = papp_alloc(n, PAPP_MEM_LARGE | PAPP_MEM_DMA, 64);
    if (!d) return false;
    if (!p4g_ppa_sprite_fill(o, d, s)) { papp_free(d); return false; }
    return true;
}

static inline void p4g_ppa_sprite_free(p4g_ppa_sprite *o)
{
    if (!o) return;
    if (o->pixels) papp_free(o->pixels);
    *o = (p4g_ppa_sprite){0};
}

/* How the PPA should draw it: all zero is "as it is". */
typedef struct {
    uint16_t scale;      /* 256 = 1.0 (0 too), in steps of 1/16 (16..4096); not for A8 */
    uint8_t rotate;      /* quarter turns counter-clockwise; not for A8 */
    uint8_t alpha;       /* the whole sprite at alpha/255; 0 = opaque */
    bool mirror_x, mirror_y;
    bool tinted;         /* A8: draw in `tint` instead of o->color */
    uint16_t tint;
    int16_t sx, sy, sw, sh;  /* a part of the sprite (a sheet's frame); sw 0 = all */
} p4g_ppa_look;

/* Draws o with its top-left corner at (x, y) of the surface p last began, clipped.
 * 0 = drawn; the Launcher's error otherwise (PAPP_E_UNSUPPORTED: no blit). */
static inline int p4g_papp_sprite_draw(p4g_papp *p, const p4g_ppa_sprite *o, int x, int y, const p4g_ppa_look *l)
{
    if (!o || !o->pixels) return PAPP_E_ARG;
    static const p4g_ppa_look none = { 0 };
    if (!l) l = &none;
    int sx = l->sx, sy = l->sy, sw = l->sw ? l->sw : o->w, sh = l->sh ? l->sh : o->h;
    if (sx < 0 || sy < 0 || sw <= 0 || sh <= 0 || sx + sw > o->w || sy + sh > o->h) return PAPP_E_ARG;
    size_t bpp = o->format == P4G_PPA_ARGB8888 ? 4 : o->format == P4G_PPA_A8 ? 1 : 2;
    papp_blit_t b = {
        .pixels = (const uint8_t *)o->pixels + ((size_t)sy * o->w + sx) * bpp,
        .w = (uint16_t)sw, .h = (uint16_t)sh, .stride = o->w,
        .format = o->format,
        .flags = (uint8_t)((o->colorkey ? PAPP_BLIT_COLORKEY : 0) | (l->alpha ? PAPP_BLIT_ALPHA : 0) |
                           (l->mirror_x ? PAPP_BLIT_MIRROR_X : 0) | (l->mirror_y ? PAPP_BLIT_MIRROR_Y : 0)),
        .x = (int16_t)x, .y = (int16_t)y,
        .key = o->key,
        .color = l->tinted ? l->tint : o->color,
        .alpha = l->alpha ? l->alpha : 255,
        .rotate = (uint8_t)(l->rotate & 3),
        .scale_x = l->scale, .scale_y = l->scale,
    };
    return p4g_papp_sprite(p, &b);
}
#endif

#endif
