/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * p4g_ppa_sprite.h's conversion, checked against the CPU: each format is made
 * into the PPA's picture, drawn by a model of what the PPA's blend does with it
 * (colour key, A8 in one colour, ARGB8888 over RGB565), and compared with
 * e3d_sprite_draw on the same background. Exact for the keyed and opaque
 * formats; within two steps of RGB565 (green has six bits) for the blended
 * alpha, where the CPU uses 32 levels of alpha and the PPA 256. */
#define P4G_PPA_NO_PAPP
#include "p4g_ppa_sprite.h"

#include <stdio.h>
#include <stdlib.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); fails++; } } while (0)

enum { FW = 64, FH = 48 };

static unsigned x5(unsigned v) { return v << 3 | v >> 2; }
static unsigned x6(unsigned v) { return v << 2 | v >> 4; }

/* the PPA's blend, as Gil's lx_comp_blit sets it up: background RGB565, the
 * picture in its format, colour key compared as the RGB565 value */
static void ppa_model(uint16_t *fb, int x0, int y0, const p4g_ppa_sprite *o, uint16_t color)
{
    for (int y = 0; y < o->h; y++)
        for (int x = 0; x < o->w; x++) {
            int fx = x0 + x, fy = y0 + y;
            if (fx < 0 || fy < 0 || fx >= FW || fy >= FH) continue;
            uint16_t *d = fb + fy * FW + fx;
            size_t i = (size_t)y * o->w + x;
            unsigned a, r, g, b;
            if (o->format == P4G_PPA_RGB565) {
                uint16_t c = ((const uint16_t *)o->pixels)[i];
                if (o->colorkey && c == o->key) continue;
                *d = c;
                continue;
            } else if (o->format == P4G_PPA_A8) {
                a = ((const uint8_t *)o->pixels)[i];
                r = x5(color >> 11); g = x6((color >> 5) & 63); b = x5(color & 31);
            } else {
                uint32_t c = ((const uint32_t *)o->pixels)[i];
                a = c >> 24; r = (c >> 16) & 255; g = (c >> 8) & 255; b = c & 255;
            }
            unsigned br = x5(*d >> 11), bg = x6((*d >> 5) & 63), bb = x5(*d & 31);
            r = (r * a + br * (255 - a) + 127) / 255;
            g = (g * a + bg * (255 - a) + 127) / 255;
            b = (b * a + bb * (255 - a) + 127) / 255;
            *d = (uint16_t)((r >> 3) << 11 | (g >> 2) << 5 | (b >> 3));
        }
}

static void background(uint16_t *fb)
{
    for (int i = 0; i < FW * FH; i++) fb[i] = (uint16_t)(i * 2654435761u >> 16);
}

/* draws s both ways at (x, y) and returns the largest step in any channel */
static int compare(const e3d_sprite *s, int x, int y, int32_t tint, const char *what, int *drawn)
{
    static uint16_t a[FW * FH], b[FW * FH];
    p4g_ppa_sprite o;
    size_t n = p4g_ppa_sprite_size(s);
    void *mem = malloc(n);
    CHECK(n && mem && p4g_ppa_sprite_fill(&o, mem, s), "%s: not converted", what);
    background(a);
    background(b);
    if (tint >= 0) e3d_sprite_draw_tinted(a, FW, FW, FH, x, y, s, (uint16_t)tint);
    else e3d_sprite_draw(a, FW, FW, FH, x, y, s);
    ppa_model(b, x, y, &o, tint >= 0 ? (uint16_t)tint : o.color);
    int worst = 0;
    *drawn = 0;
    for (int i = 0; i < FW * FH; i++) {
        uint16_t bgc = (uint16_t)(i * 2654435761u >> 16);
        if (a[i] != bgc || b[i] != bgc) (*drawn)++;
        int d[3] = { abs((a[i] >> 11) - (b[i] >> 11)), abs(((a[i] >> 5) & 63) - ((b[i] >> 5) & 63)),
                     abs((a[i] & 31) - (b[i] & 31)) };
        for (int k = 0; k < 3; k++) if (d[k] > worst) worst = d[k];
    }
    free(mem);
    return worst;
}

int main(void)
{
    enum { SW = 20, SH = 14 };
    static uint16_t rgb[SW * SH];
    static uint8_t idx[SW * SH], alpha[SW * SH], mono[((SW + 7) / 8) * SH];
    static uint16_t pal[5] = { 0xF81F, 0x07E0, 0xFFFF, 0x1234, 0xF800 };   /* uses 0xF81F itself */
    for (int i = 0; i < SW * SH; i++) {
        rgb[i] = (uint16_t)(i * 40503u);
        idx[i] = (uint8_t)(i % 7);           /* 5 and 6 are past the palette: not drawn */
        alpha[i] = (uint8_t)(i * 37);        /* every level, 0 and 255 among them */
    }
    for (int i = 0; i < (int)sizeof mono; i++) mono[i] = (uint8_t)(i * 89 + 3);
    rgb[3] = 0x4208;   /* the key below */

    int drawn, w;
    e3d_sprite s = { SW, SH, E3D_SPRITE_RGB565, 0, 0, 0, 0, 0, NULL, rgb, NULL, NULL };
    w = compare(&s, 5, 7, -1, "RGB565", &drawn);
    CHECK(w == 0 && drawn > 0, "RGB565 differs by %d", w);
    s.flags = E3D_SPRITE_KEY; s.key = 0x4208;
    w = compare(&s, -3, 40, -1, "RGB565 keyed, clipped", &drawn);
    CHECK(w == 0, "RGB565 keyed differs by %d", w);

    s = (e3d_sprite){ SW, SH, E3D_SPRITE_PAL8, 0, 0, 0, 0, 5, pal, idx, NULL, NULL };
    w = compare(&s, 50, -2, -1, "PAL8 with holes", &drawn);
    CHECK(w == 0, "PAL8 differs by %d", w);
    s.flags = E3D_SPRITE_KEY; s.key = 2;
    w = compare(&s, 10, 10, -1, "PAL8 keyed", &drawn);
    CHECK(w == 0, "PAL8 keyed differs by %d", w);
    {   /* the key colour is none the palette draws, even when 0xF81F is in it */
        p4g_ppa_sprite o; static uint16_t m[SW * SH];
        p4g_ppa_sprite_fill(&o, m, &s);
        CHECK(o.colorkey && o.key != 0xF81F && o.key != 0x07E0 && o.key != 0x1234 && o.key != 0xF800,
              "PAL8 key 0x%04x is a drawn colour", o.key);
    }
    {   /* a palette with no holes needs no key at all */
        static uint8_t full[SW * SH];
        for (int i = 0; i < SW * SH; i++) full[i] = (uint8_t)(i % 5);
        e3d_sprite f = { SW, SH, E3D_SPRITE_PAL8, 0, 0, 0, 0, 5, pal, full, NULL, NULL };
        p4g_ppa_sprite o; static uint16_t m[SW * SH];
        CHECK(p4g_ppa_sprite_fill(&o, m, &f) && !o.colorkey, "PAL8 without holes keyed");
        CHECK(compare(&f, 1, 1, -1, "PAL8 full", &drawn) == 0, "PAL8 full differs");
    }

    s = (e3d_sprite){ SW, SH, E3D_SPRITE_MONO, E3D_SPRITE_KEY, 0, 0xFFE0, 0x0000, 0, NULL, mono, NULL, NULL };
    CHECK(p4g_ppa_sprite_format(&s) == P4G_PPA_A8, "MONO keyed is not A8");
    w = compare(&s, 30, 20, -1, "MONO keyed", &drawn);
    CHECK(w == 0, "MONO keyed differs by %d", w);
    w = compare(&s, 30, 20, 0x07FF, "MONO tinted", &drawn);
    CHECK(w == 0, "MONO tinted differs by %d", w);
    s.flags = 0;
    CHECK(p4g_ppa_sprite_format(&s) == P4G_PPA_RGB565, "MONO opaque is not RGB565");
    w = compare(&s, 2, 30, -1, "MONO opaque", &drawn);
    CHECK(w == 0, "MONO opaque differs by %d", w);

    s = (e3d_sprite){ SW, SH, E3D_SPRITE_RGB565A8, 0, 0, 0, 0, 0, NULL, rgb, alpha, NULL };
    w = compare(&s, 40, 30, -1, "RGB565A8", &drawn);
    CHECK(w <= 2 && drawn > 0, "RGB565A8 differs by %d steps", w);
    printf("RGB565A8: the CPU and the PPA differ by at most %d step(s)\n", w);
    {   /* opaque and transparent pixels are exact */
        p4g_ppa_sprite o; static uint32_t m[SW * SH];
        p4g_ppa_sprite_fill(&o, m, &s);
        CHECK(m[0] >> 24 == 0 && m[0] == 0, "alpha 0 kept wrongly: %08x", (unsigned)m[0]);
        CHECK((m[1] & 0xFFFFFF) == ((x5(rgb[1] >> 11) << 16) | (x6((rgb[1] >> 5) & 63) << 8) | x5(rgb[1] & 31)),
              "ARGB8888 colour wrong");
    }

    s.format = 9;
    CHECK(p4g_ppa_sprite_size(&s) == 0, "an unknown format is converted");
    printf(fails ? "%d failure(s)\n" : "sprite_ppa: all good\n", fails);
    return fails != 0;
}
