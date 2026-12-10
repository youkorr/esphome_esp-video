/* SPDX-License-Identifier: MIT
 * Sprite demo: the four formats of e3d_sprite.h over a moving background, each
 * timed. On the Launcher it runs until the app is left, shows the timings on the
 * panel, and after 600 frames writes /sd/sprite_demo.csv. On a computer it draws
 * frame 60 and writes it as a PPM (examples/sprite_demo/main.c out.ppm).
 *
 * The pictures are made by make_assets.py and tools/make_sprite.py. */
#include "e3d.h"
#include "e3d_sprite.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "assets/icon_mono.h"
#include "assets/kart_pal8.h"
#include "assets/orb_rgba.h"
#include "assets/photo_rgb565.h"

#define W 400
#define H 240
#define CSV_AFTER 600

enum { F_MONO, F_PAL8, F_RGB565, F_RGBA, NF };
static const char *const k_name[NF] = { "MONO", "PAL8", "RGB565", "RGBA" };

typedef struct {
    e3d_sprite icon, kart, photo, orb;
    int64_t us[NF];       /* this second's drawing time, by format */
    int64_t px[NF];       /* this second's pixels drawn, by format */
    int64_t total_us[NF], total_px[NF];
    int shown_us[NF], fps, frames_this_second;
    int64_t second_start;
} demo;

#ifdef E3D_HOST
#include <time.h>
static int64_t now_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
#else
#include "p4g_papp.h"
static int64_t now_us(void) { return papp_time_us(); }
#endif

static bool demo_init(demo *d)
{
    memset(d, 0, sizeof *d);
    return e3d_sprite_from_blob(&d->icon, icon_mono, sizeof icon_mono) &&
           e3d_sprite_from_blob(&d->kart, kart_pal8, sizeof kart_pal8) &&
           e3d_sprite_from_blob(&d->photo, photo_rgb565, sizeof photo_rgb565) &&
           e3d_sprite_from_blob(&d->orb, orb_rgba, sizeof orb_rgba);
}

/* a slow diagonal pattern, so the alpha has something to blend over */
static void background(uint16_t *fb, int stride, unsigned frame)
{
    for (int y = 0; y < H; y++) {
        uint16_t *row = fb + (size_t)y * stride;
        int g = 8 + y * 20 / H;
        for (int x = 0; x < W; x++) {
            int band = ((x + y + (int)frame) >> 4) & 1;
            row[x] = (uint16_t)((band ? 4 : 2) << 11 | (g + band * 6) << 5 | (band ? 14 : 9));
        }
    }
}

static int bounce(int t, int range)
{
    int p = t % (2 * range);
    return p < range ? p : 2 * range - p;
}

static void timed(demo *d, int f, int pixels, int64_t start)
{
    int64_t us = now_us() - start;
    d->us[f] += us;
    d->px[f] += pixels;
    d->total_us[f] += us;
    d->total_px[f] += pixels;
}

static void demo_draw(demo *d, uint16_t *fb, int stride, unsigned frame)
{
    background(fb, stride, frame);
    int64_t t;

    /* RGB565: a picture, opaque */
    t = now_us();
    e3d_sprite_draw(fb, stride, W, H, 16, 36, &d->photo);
    timed(d, F_RGB565, d->photo.w * d->photo.h, t);

    /* MONO: one icon in six colours, the colour turning */
    static const uint16_t tints[6] = { 0xF800, 0xFD20, 0xFFE0, 0x07E0, 0x07FF, 0xF81F };
    t = now_us();
    for (int i = 0; i < 6; i++)
        e3d_sprite_draw_tinted(fb, stride, W, H, 160 + i * 36, 40, &d->icon, tints[(i + frame / 10) % 6]);
    timed(d, F_MONO, 6 * d->icon.w * d->icon.h, t);

    /* PAL8: the kart crossing the screen, four frames from one sheet */
    t = now_us();
    int kx = (int)(frame * 2 % (W + 64)) - 32, fr = (int)(frame / 6) % 4;
    e3d_sprite_draw_part(fb, stride, W, H, kx, 150, &d->kart, fr * 32, 0, 32, 24);
    e3d_sprite_draw_part(fb, stride, W, H, (kx + 180) % (W + 64) - 32, 186, &d->kart, ((fr + 2) % 4) * 32, 0, 32, 24);
    timed(d, F_PAL8, 2 * 32 * 24, t);

    /* RGBA: a glowing ball bouncing over all of it, its edge fading in */
    t = now_us();
    e3d_sprite_draw(fb, stride, W, H, bounce((int)frame * 3, W - 48), 24 + bounce((int)frame * 2, H - 72), &d->orb);
    timed(d, F_RGBA, d->orb.w * d->orb.h, t);

    /* the timings of the last second, in microseconds a frame */
    char line[64];
    for (int f = 0; f < NF; f++) {
        snprintf(line, sizeof line, "%-6s %4d US", k_name[f], d->shown_us[f]);
        e3d_text(fb, stride, W, H, 160, 100 + f * 10, line, 0xFFFF, 1);
    }
    snprintf(line, sizeof line, "FPS %d", d->fps);
    e3d_text(fb, stride, W, H, 160, 146, line, 0xFFE0, 1);
    e3d_text(fb, stride, W, H, 16, 8, "E3D SPRITES: MONO PAL8 RGB565 RGBA", 0xFFFF, 1);

    int64_t now = now_us();
    if (!d->second_start)
        d->second_start = now;
    d->frames_this_second++;
    if (now - d->second_start >= 1000000) {
        for (int f = 0; f < NF; f++) {
            d->shown_us[f] = (int)(d->us[f] / d->frames_this_second);
            d->us[f] = d->px[f] = 0;
        }
        d->fps = (int)((int64_t)d->frames_this_second * 1000000 / (now - d->second_start));
        d->frames_this_second = 0;
        d->second_start = now;
    }
}

static void write_csv(const demo *d, const char *path, unsigned frames)
{
    FILE *f = fopen(path, "w");
    if (!f)
        return;
    fprintf(f, "format,frames,pixels_a_frame,us_a_frame,ns_a_pixel\n");
    for (int i = 0; i < NF; i++) {
        double us = (double)d->total_us[i], px = (double)d->total_px[i];
        fprintf(f, "%s,%u,%.0f,%.1f,%.2f\n", k_name[i], frames, frames ? px / frames : 0,
                frames ? us / frames : 0, px > 0 ? us * 1000.0 / px : 0);
    }
    fclose(f);
}

#ifdef E3D_HOST
int main(int argc, char **argv)
{
    static demo d;
    static uint16_t fb[W * H];
    if (!demo_init(&d))
        return 1;
    for (unsigned frame = 0; frame <= 60; frame++)
        demo_draw(&d, fb, W, frame);
    if (argc > 1) {
        FILE *f = fopen(argv[1], "wb");
        if (!f)
            return 3;
        fprintf(f, "P6\n%d %d\n255\n", W, H);
        for (int i = 0; i < W * H; i++) {
            unsigned char rgb[3] = { (unsigned char)((fb[i] >> 11) * 255 / 31),
                                     (unsigned char)(((fb[i] >> 5) & 63) * 255 / 63),
                                     (unsigned char)((fb[i] & 31) * 255 / 31) };
            fwrite(rgb, 1, 3, f);
        }
        fclose(f);
    }
    return 0;
}
#else
PAPP_MANIFEST(.id = "youkorr.p4g_sprite_demo", .name = "3D SDK Sprite Demo",
              .version = PAPP_APP_VERSION, .main_stack = 16384);
int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    static demo d;
    p4g_papp display = { 0 };
    if (!demo_init(&d) || !p4g_papp_open(&display, W, H, PAPP_SCALE_FIT_ASPECT))
        return 1;
    int rc = 0;
    unsigned frame = 0;
    while (!papp_exit_requested()) {
        if (!p4g_begin(&display.target)) {
            rc = 3;
            break;
        }
        demo_draw(&d, display.target.pixels, display.target.stride, frame);
        if (p4g_end(&display.target)) {
            rc = 4;
            break;
        }
        if (++frame == CSV_AFTER)
            write_csv(&d, "/sd/sprite_demo.csv", frame);
    }
    p4g_papp_close(&display);
    return rc;
}
#endif
