/*
 * SPDX-License-Identifier: MIT
 * e3d sprites, see include/e3d_sprite.h. Included at the end of e3d.c, so the
 * build lists that name the engine's sources one by one need nothing new.
 */
#include "e3d_sprite.h"

#include <string.h>

static uint16_t spr_u16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }

bool e3d_sprite_from_blob(e3d_sprite *s, const void *blob, size_t n)
{
    const uint8_t *b = blob;
    if (!b || n < E3D_SPRITE_HEADER || ((uintptr_t)b & 1) || memcmp(b, "E3DS", 4) || b[4] != 1)
        return false;
    e3d_sprite t = { 0 };
    t.format = b[5];
    t.flags = b[6];
    t.w = spr_u16(b + 8);
    t.h = spr_u16(b + 10);
    t.key = spr_u16(b + 12);
    t.fg = spr_u16(b + 14);
    t.bg = spr_u16(b + 16);
    t.ncolors = spr_u16(b + 18);
    size_t px = (size_t)t.w * t.h, at = E3D_SPRITE_HEADER, need;
    switch (t.format) {
    case E3D_SPRITE_MONO:
        need = (size_t)((t.w + 7) / 8) * t.h;
        break;
    case E3D_SPRITE_PAL8:
        if (t.ncolors < 1 || t.ncolors > 256)
            return false;
        if (n < at + 2u * t.ncolors)
            return false;
        t.palette = (const uint16_t *)(b + at);
        at += 2u * t.ncolors;
        need = px;
        break;
    case E3D_SPRITE_RGB565:
        need = 2 * px;
        break;
    case E3D_SPRITE_RGB565A8:
        need = 3 * px;
        break;
    default:
        return false;
    }
    if (n < at + need)
        return false;
    t.pixels = b + at;
    if (t.format == E3D_SPRITE_RGB565A8)
        t.alpha = b + at + 2 * px;
    *s = t;
    return true;
}

/* RGB565 spread to 0x07E0F81F, so one multiply blends all three channels (as the fog does) */
static inline uint16_t spr_blend(uint16_t dst, uint16_t src, unsigned a)
{
    unsigned k = (a + 4) >> 3;   /* 0..32 */
    uint32_t s = (src | (uint32_t)src << 16) & 0x07E0F81Fu, d = (dst | (uint32_t)dst << 16) & 0x07E0F81Fu;
    uint32_t r = ((s * k + d * (32 - k)) >> 5) & 0x07E0F81Fu;
    return (uint16_t)(r | r >> 16);
}

/* tint: a colour for every drawn pixel of a MONO sprite, or -1 */
static void spr_draw(uint16_t *fb, int stride, int fw, int fh, int x, int y, const e3d_sprite *s,
                     int sx, int sy, int sw, int sh, int32_t tint)
{
    if (!fb || !s || !s->pixels)
        return;
    /* the part, inside the sprite */
    if (sx < 0) { sw += sx; x -= sx; sx = 0; }
    if (sy < 0) { sh += sy; y -= sy; sy = 0; }
    if (sx + sw > s->w) sw = s->w - sx;
    if (sy + sh > s->h) sh = s->h - sy;
    /* and inside the frame */
    if (x < 0) { sw += x; sx -= x; x = 0; }
    if (y < 0) { sh += y; sy -= y; y = 0; }
    if (x + sw > fw) sw = fw - x;
    if (y + sh > fh) sh = fh - y;
    if (sw <= 0 || sh <= 0)
        return;
    bool key = (s->flags & E3D_SPRITE_KEY) != 0;
    for (int r = 0; r < sh; r++) {
        uint16_t *d = fb + (size_t)(y + r) * stride + x;
        int row = sy + r;
        switch (s->format) {
        case E3D_SPRITE_MONO: {
            const uint8_t *p = (const uint8_t *)s->pixels + (size_t)row * ((s->w + 7) / 8);
            uint16_t fg = tint >= 0 ? (uint16_t)tint : s->fg;
            for (int i = 0; i < sw; i++) {
                int c = sx + i;
                if (p[c >> 3] & (0x80 >> (c & 7)))
                    d[i] = fg;
                else if (!key)
                    d[i] = s->bg;
            }
            break;
        }
        case E3D_SPRITE_PAL8: {
            const uint8_t *p = (const uint8_t *)s->pixels + (size_t)row * s->w + sx;
            for (int i = 0; i < sw; i++) {
                unsigned v = p[i];
                if ((key && v == s->key) || v >= s->ncolors)
                    continue;
                d[i] = s->palette[v];
            }
            break;
        }
        case E3D_SPRITE_RGB565: {
            const uint16_t *p = (const uint16_t *)s->pixels + (size_t)row * s->w + sx;
            if (!key) {
                memcpy(d, p, sizeof(uint16_t) * (size_t)sw);
                break;
            }
            for (int i = 0; i < sw; i++)
                if (p[i] != s->key)
                    d[i] = p[i];
            break;
        }
        case E3D_SPRITE_RGB565A8: {
            const uint16_t *p = (const uint16_t *)s->pixels + (size_t)row * s->w + sx;
            const uint8_t *a = s->alpha + (size_t)row * s->w + sx;
            for (int i = 0; i < sw; i++) {
                unsigned v = a[i];
                if (v == 255)
                    d[i] = p[i];
                else if (v)
                    d[i] = spr_blend(d[i], p[i], v);
            }
            break;
        }
        default:
            return;
        }
    }
}

void e3d_sprite_draw(uint16_t *pixels, int stride, int w, int h, int x, int y, const e3d_sprite *s)
{
    if (s)
        spr_draw(pixels, stride, w, h, x, y, s, 0, 0, s->w, s->h, -1);
}

void e3d_sprite_draw_tinted(uint16_t *pixels, int stride, int w, int h, int x, int y,
                            const e3d_sprite *s, uint16_t color)
{
    if (s)
        spr_draw(pixels, stride, w, h, x, y, s, 0, 0, s->w, s->h, color);
}

void e3d_sprite_draw_part(uint16_t *pixels, int stride, int w, int h, int x, int y,
                          const e3d_sprite *s, int sx, int sy, int sw, int sh)
{
    spr_draw(pixels, stride, w, h, x, y, s, sx, sy, sw, sh, -1);
}
