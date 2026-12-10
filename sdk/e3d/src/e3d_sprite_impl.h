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

void e3d_sprite_draw_part_tinted(uint16_t *pixels, int stride, int w, int h, int x, int y,
                                 const e3d_sprite *s, int sx, int sy, int sw, int sh, int32_t tint)
{
    spr_draw(pixels, stride, w, h, x, y, s, sx, sy, sw, sh, tint < 0 ? -1 : (int32_t)(uint16_t)tint);
}

/* ── From RGBA decoded on the panel ──────────────────────────────────────── */

/* the same rounding as tools/make_sprite.py, so both make the same sprite */
static uint16_t spr_565(const uint8_t *p)
{
    unsigned r = (p[0] * 31u + 127) / 255, g = (p[1] * 63u + 127) / 255, b = (p[2] * 31u + 127) / 255;
    return (uint16_t)(r << 11 | g << 5 | b);
}

/* brightness in whole numbers, ties by colour: the same order as tools/make_sprite.py */
static uint64_t spr_luma(uint32_t c)
{
    return (uint64_t)(299u * (c >> 16) + 587u * ((c >> 8) & 255) + 114u * (c & 255)) << 24 | c;
}

/* the distinct opaque colours, while there are at most 257: an open-addressed set */
#define SPR_SET 1024
typedef struct {
    uint32_t key[SPR_SET];   /* 0xFFFFFFFF: empty */
    int n;
} spr_set;

static int spr_set_add(spr_set *s, uint32_t c)
{
    uint32_t h = (c * 2654435761u) >> 22;
    for (;; h = (h + 1) & (SPR_SET - 1)) {
        if (s->key[h] == c)
            return 0;
        if (s->key[h] == 0xFFFFFFFFu) {
            if (s->n > 256)
                return -1;   /* full enough: more than 256 is all the answer needs */
            s->key[h] = c;
            s->n++;
            return 1;
        }
    }
}

static int spr_cmp(const void *a, const void *b)
{
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return x < y ? -1 : x > y;
}

static int spr_index(const uint32_t *pal, int n, uint32_t c)
{
    int lo = 0, hi = n - 1;
    while (lo <= hi) {
        int m = (lo + hi) / 2;
        if (pal[m] == c)
            return m;
        if (pal[m] < c) lo = m + 1;
        else hi = m - 1;
    }
    return 0;
}

bool e3d_sprite_from_rgba(e3d_sprite *s, const uint8_t *rgba, int w, int h, int stride, int format)
{
    const int thr = 128;
    if (!s || !rgba || w < 1 || h < 1 || w > 65535 || h > 65535)
        return false;
    if (stride == 0)
        stride = w * 4;
    if (stride < w * 4)
        return false;
#define PX(x, y) (rgba + (size_t)(y) * stride + (size_t)(x) * 4)
#define RGB(p) ((uint32_t)(p)[0] << 16 | (uint32_t)(p)[1] << 8 | (p)[2])
    bool soft = false, holes = false, any = false;
    uint32_t bright = 0xFFFFFF, dark = 0;   /* MONO: the brightest and darkest opaque colours, of all of them */
    spr_set *set = malloc(sizeof *set);
    if (!set)
        return false;
    memset(set->key, 0xFF, sizeof set->key);
    set->n = 0;
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            const uint8_t *p = PX(x, y);
            soft |= p[3] > 0 && p[3] < 255;
            if (p[3] < thr) {
                holes = true;
                continue;
            }
            uint32_t c = RGB(p);
            if (!any || spr_luma(c) > spr_luma(bright)) bright = c;
            if (!any || spr_luma(c) < spr_luma(dark)) dark = c;
            any = true;
            if (set->n <= 256)
                spr_set_add(set, c);
        }
    int ncol = set->n;   /* 257 means "more than 256" */
    if (!format) {
        if (soft)
            format = E3D_SPRITE_RGB565A8;
        else if (ncol <= 1 || (ncol == 2 && !holes))
            format = E3D_SPRITE_MONO;
        else if (ncol + holes <= 256)
            format = E3D_SPRITE_PAL8;
        else
            format = holes ? E3D_SPRITE_RGB565A8 : E3D_SPRITE_RGB565;
    }
    size_t px = (size_t)w * h, size;
    switch (format) {
    case E3D_SPRITE_MONO: size = (size_t)((w + 7) / 8) * h; break;
    case E3D_SPRITE_PAL8:
        if (ncol + holes > 256) { free(set); return false; }
        size = 512 + px;
        break;
    case E3D_SPRITE_RGB565: size = 2 * px; break;
    case E3D_SPRITE_RGB565A8: size = 3 * px; break;
    default: free(set); return false;
    }
    uint8_t *mem = malloc(size);
    if (!mem) { free(set); return false; }
    e3d_sprite t = { 0 };
    t.w = (uint16_t)w;
    t.h = (uint16_t)h;
    t.format = (uint8_t)format;
    t.owned = mem;

    if (format == E3D_SPRITE_RGB565A8) {
        uint16_t *c = (uint16_t *)mem;
        uint8_t *a = mem + 2 * px;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const uint8_t *p = PX(x, y);
                c[(size_t)y * w + x] = spr_565(p);
                a[(size_t)y * w + x] = p[3];
            }
        t.pixels = c;
        t.alpha = a;
    } else if (format == E3D_SPRITE_RGB565) {
        uint16_t *c = (uint16_t *)mem;
        if (holes) {
            /* a key colour no opaque pixel has, chosen as the tool chooses it */
            uint8_t *used = calloc(8192, 1);
            if (!used) { free(mem); free(set); return false; }
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++) {
                    const uint8_t *p = PX(x, y);
                    if (p[3] >= thr) { uint16_t v = spr_565(p); used[v >> 3] |= (uint8_t)(1 << (v & 7)); }
                }
            static const uint16_t first[4] = { 0xF81F, 0x07E0, 0x001F, 0xFFE0 };
            uint32_t key = 0x10000;
            for (int i = 0; i < 4 && key > 0xFFFF; i++)
                if (!(used[first[i] >> 3] & (1 << (first[i] & 7)))) key = first[i];
            for (uint32_t v = 0; v <= 0xFFFF && key > 0xFFFF; v++)
                if (!(used[v >> 3] & (1 << (v & 7)))) key = v;
            free(used);
            if (key > 0xFFFF) { free(mem); free(set); return false; }   /* every colour used: ask for RGB565A8 */
            t.flags = E3D_SPRITE_KEY;
            t.key = (uint16_t)key;
        }
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const uint8_t *p = PX(x, y);
                c[(size_t)y * w + x] = holes && p[3] < thr ? t.key : spr_565(p);
            }
        t.pixels = c;
    } else if (format == E3D_SPRITE_PAL8) {
        uint32_t pal[256];
        int n = 0;
        for (int i = 0; i < SPR_SET; i++)
            if (set->key[i] != 0xFFFFFFFFu) pal[n++] = set->key[i];
        qsort(pal, (size_t)n, sizeof pal[0], spr_cmp);   /* the tool's order: by red, then green, then blue */
        uint16_t *p565 = (uint16_t *)mem;
        for (int i = 0; i < n; i++) {
            uint8_t c[3] = { (uint8_t)(pal[i] >> 16), (uint8_t)(pal[i] >> 8), (uint8_t)pal[i] };
            p565[i] = spr_565(c);
        }
        uint8_t *idx = mem + 512;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const uint8_t *p = PX(x, y);
                idx[(size_t)y * w + x] = (uint8_t)(p[3] < thr ? n : spr_index(pal, n, RGB(p)));
            }
        if (holes) {
            p565[n] = 0;
            t.flags = E3D_SPRITE_KEY;
            t.key = (uint16_t)n;
        }
        t.ncolors = (uint16_t)(n + holes);
        t.palette = p565;
        t.pixels = idx;
    } else {   /* MONO: 1 where a pixel is nearer fg than bg; fg the brightest colour, bg the darkest */
        uint32_t fg = any ? bright : 0xFFFFFF, bg = ncol > 1 && !holes ? dark : 0;
        memset(mem, 0, size);
        int rb = (w + 7) / 8;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const uint8_t *p = PX(x, y);
                if (p[3] < thr)
                    continue;
                int df = 0, db = 0;
                for (int k = 0; k < 3; k++) {
                    int f = p[k] - (int)((fg >> (16 - 8 * k)) & 255), b = p[k] - (int)((bg >> (16 - 8 * k)) & 255);
                    df += f * f;
                    db += b * b;
                }
                if (df <= db)
                    mem[(size_t)y * rb + (x >> 3)] |= (uint8_t)(0x80 >> (x & 7));
            }
        uint8_t f3[3] = { (uint8_t)(fg >> 16), (uint8_t)(fg >> 8), (uint8_t)fg }, b3[3] = { (uint8_t)(bg >> 16), (uint8_t)(bg >> 8), (uint8_t)bg };
        t.fg = spr_565(f3);
        t.bg = spr_565(b3);
        t.flags = holes ? E3D_SPRITE_KEY : 0;
        t.pixels = mem;
    }
#undef PX
#undef RGB
    free(set);
    *s = t;
    return true;
}

void e3d_sprite_free(e3d_sprite *s)
{
    if (!s)
        return;
    if (s->owned)
        free(s->owned);
    memset(s, 0, sizeof *s);
}
