/*
 * SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * A game's sprites over a game's 3D, drawn four ways in turn so one run
 * compares them on the same race: no sprites; by the CPU after e3d_end
 * (e3d_sprite_draw); by the PPA after e3d_end (p4g_ppa_sprite.h); and by the
 * renderer itself, into each band while it is in internal SRAM, on both cores
 * (e3d_sprite_queue). 300 frames each, round and round. Used by the k60e_spr
 * build of Gil's Space Karting. The frame time against "none" is what each costs.
 *
 * The set is what a HUD over a race holds: 6 glowing orbs with soft edges
 * (RGB565A8 / ARGB8888), 4 karts from one PAL8 sheet, 8 icons in one MONO
 * picture tinted 8 ways. 18 sprites a frame.
 *
 * Call spr_overlay_queue before e3d_end, with the 3D target's size (it lays the
 * sprites out over the 3D, and queues them in the "tile" mode), then
 * spr_overlay_draw after e3d_end and before p4g_end (the PPA must find the 3D
 * written), with where the 3D target sits in the frame; spr_overlay_frame with
 * the frame's time once it is shown; spr_overlay_report writes key=value lines
 * for a status file.
 *
 * Define SPR_OVERLAY_HOST for a computer: the PPA mode then draws with the
 * CPU and is counted as fallback.
 */
#ifndef SPR_OVERLAY_H
#define SPR_OVERLAY_H

#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "e3d.h"
#include "e3d_sprite.h"
#ifdef SPR_OVERLAY_HOST
#define P4G_PPA_NO_PAPP
#endif
#include "p4g_ppa_sprite.h"

#include "../sprite_demo/assets/icon_mono.h"
#include "../sprite_demo/assets/kart_pal8.h"
#include "../sprite_demo/assets/orb_rgba.h"

#define SPR_PHASE 300
enum { SPR_NONE, SPR_CPU, SPR_PPA, SPR_TILE, SPR_MODES };
static const char *const spr_mode_name[SPR_MODES] = { "none", "cpu", "ppa", "tile" };

typedef struct { int x, y, sx; uint16_t tint; } spr_place;

typedef struct {
    e3d_sprite orb, kart, icon;
    p4g_ppa_sprite p_orb, p_kart, p_icon;
    int ppa_ready;                 /* the three converted */
    unsigned frame;                /* frames drawn, for the phase */
    int mode;                      /* this frame's */
    spr_place p[18];               /* this frame's layout, in the 3D target's coordinates */
    int n, w, h;                   /* and the 3D target's size, which every mode clips to */
    uint64_t frames[SPR_MODES], frame_us[SPR_MODES], sprite_us[SPR_MODES];
    uint32_t max_frame_us[SPR_MODES];
    uint32_t ppa_errors, ppa_fallback_frames, last_error, queue_refused;
} spr_overlay;

static int64_t spr_now(void);
#ifdef SPR_OVERLAY_HOST
#include <time.h>
static int64_t spr_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
#else
static int64_t spr_now(void) { return papp_time_us(); }
#endif

static inline int spr_overlay_init(spr_overlay *o)
{
    memset(o, 0, sizeof *o);
    if (!e3d_sprite_from_blob(&o->orb, orb_rgba, sizeof orb_rgba) ||
        !e3d_sprite_from_blob(&o->kart, kart_pal8, sizeof kart_pal8) ||
        !e3d_sprite_from_blob(&o->icon, icon_mono, sizeof icon_mono))
        return 0;
#ifndef SPR_OVERLAY_HOST
    o->ppa_ready = p4g_ppa_sprite_make(&o->p_orb, &o->orb) && p4g_ppa_sprite_make(&o->p_kart, &o->kart) &&
                   p4g_ppa_sprite_make(&o->p_icon, &o->icon);
#endif
    return 1;
}

static inline void spr_overlay_free(spr_overlay *o)
{
#ifndef SPR_OVERLAY_HOST
    p4g_ppa_sprite_free(&o->p_orb);
    p4g_ppa_sprite_free(&o->p_kart);
    p4g_ppa_sprite_free(&o->p_icon);
#endif
    (void)o;
}

static inline int spr_bounce(int t, int range)
{
    if (range <= 0) return 0;
    int p = t % (2 * range);
    return p < range ? p : 2 * range - p;
}

/* where sprite i is at frame f, inside w x h */
static inline int spr_layout(spr_place *p, int w, int h, unsigned f)
{
    static const uint16_t tints[8] = { 0xF800, 0xFD20, 0xFFE0, 0x07E0, 0x07FF, 0x001F, 0xF81F, 0xFFFF };
    int n = 0, t = (int)f;
    for (int i = 0; i < 6; i++)          /* orbs: 0..5 */
        p[n++] = (spr_place){ spr_bounce(t * (2 + i) + i * 97, w - 48), spr_bounce(t * (1 + i % 3) + i * 53, h - 48), 0, 0 };
    for (int i = 0; i < 4; i++)          /* karts: 6..9, four frames of the sheet */
        p[n++] = (spr_place){ (t * 2 + i * (w / 4)) % (w + 32) - 32, h - 30 - (i & 1) * 26, ((t / 6 + i) % 4) * 32, 0 };
    for (int i = 0; i < 8; i++)          /* icons: 10..17, a row along the top */
        p[n++] = (spr_place){ 8 + i * 30, 6, 0, tints[(i + t / 20) % 8] };
    return n;
}

/* sprites from..n-1 of the layout, by the CPU */
static inline void spr_draw_cpu(uint16_t *fb, int stride, int w, int h, const spr_overlay *o, const spr_place *p,
                                int from, int n)
{
    for (int i = from; i < n; i++) {
        if (i < 6) e3d_sprite_draw(fb, stride, w, h, p[i].x, p[i].y, &o->orb);
        else if (i < 10) e3d_sprite_draw_part(fb, stride, w, h, p[i].x, p[i].y, &o->kart, p[i].sx, 0, 32, 24);
        else e3d_sprite_draw_tinted(fb, stride, w, h, p[i].x, p[i].y, &o->icon, p[i].tint);
    }
}

/* before e3d_end: this frame's mode and layout over the w x h 3D target; in the
 * "tile" mode the sprites are queued to the renderer here */
static inline void spr_overlay_queue(spr_overlay *o, e3d_t *e, int w, int h)
{
    o->mode = (int)(o->frame / SPR_PHASE % SPR_MODES);
    o->n = spr_layout(o->p, w, h, o->frame);
    o->w = w;
    o->h = h;
    o->frame++;
    if (o->mode != SPR_TILE)
        return;
    int64_t t0 = spr_now();
    for (int i = 0; i < o->n; i++) {
        const spr_place *p = &o->p[i];
        bool ok;
        if (i < 6) ok = e3d_sprite_queue(e, p->x, p->y, &o->orb);
        else if (i < 10) ok = e3d_sprite_queue_part(e, p->x, p->y, &o->kart, p->sx, 0, 32, 24, -1);
        else ok = e3d_sprite_queue_part(e, p->x, p->y, &o->icon, 0, 0, 0, 0, p->tint);
        if (!ok) o->queue_refused++;
    }
    o->sprite_us[SPR_TILE] += (uint64_t)(spr_now() - t0);   /* the queueing only: the drawing is in the raster */
}

/* after e3d_end: fb is the whole frame (fw x fh, stride), the 3D target at (x0, y0)
 * in it, display the p4g_papp the frame belongs to */
static inline void spr_overlay_draw(spr_overlay *o, uint16_t *fb, int stride, int fw, int fh, int x0, int y0,
                                    void *display)
{
    if (o->mode == SPR_NONE || o->mode == SPR_TILE)
        return;
    /* the CPU clips to the 3D target, as the renderer does; the PPA clips to the frame */
    spr_place p[18];
    int n = o->n;
    for (int i = 0; i < n; i++) {
        p[i] = o->p[i];
        p[i].x += x0;
        p[i].y += y0;
    }
    uint16_t *t3d = fb + (size_t)y0 * stride + x0;
    int w = o->w < fw - x0 ? o->w : fw - x0, h = o->h < fh - y0 ? o->h : fh - y0;
    int64_t t0 = spr_now();
    if (o->mode == SPR_CPU) {
        spr_draw_cpu(t3d, stride, w, h, o, o->p, 0, n);
    } else if (o->mode == SPR_PPA) {
        int tried = 0;
#ifndef SPR_OVERLAY_HOST
        if (o->ppa_ready && display) {
            tried = 1;
            for (int i = 0; i < n; i++) {
                int e;
                if (i < 6) {
                    e = p4g_papp_sprite_draw((p4g_papp *)display, &o->p_orb, p[i].x, p[i].y, NULL);
                } else if (i < 10) {
                    p4g_ppa_look l = { .sx = (int16_t)p[i].sx, .sw = 32, .sh = 24 };
                    e = p4g_papp_sprite_draw((p4g_papp *)display, &o->p_kart, p[i].x, p[i].y, &l);
                } else {
                    p4g_ppa_look l = { .tinted = true, .tint = p[i].tint };
                    e = p4g_papp_sprite_draw((p4g_papp *)display, &o->p_icon, p[i].x, p[i].y, &l);
                }
                if (e) {
                    /* the rest by the CPU: a frame always has all its sprites */
                    o->ppa_errors++;
                    o->last_error = (uint32_t)e;
                    spr_draw_cpu(t3d, stride, w, h, o, o->p, i, n);
                    o->ppa_fallback_frames++;
                    break;
                }
            }
        }
#endif
        (void)display;
        if (!tried) {   /* no PPA here: drawn by the CPU, and said so */
            spr_draw_cpu(t3d, stride, w, h, o, o->p, 0, n);
            o->ppa_fallback_frames++;
        }
    }
    o->sprite_us[o->mode] += (uint64_t)(spr_now() - t0);
}

/* the frame's whole time, from its start to its present returning */
static inline void spr_overlay_frame(spr_overlay *o, int64_t frame_us)
{
    int m = o->mode;
    o->frames[m]++;
    o->frame_us[m] += (uint64_t)frame_us;
    if ((uint32_t)frame_us > o->max_frame_us[m]) o->max_frame_us[m] = (uint32_t)frame_us;
}

static inline void spr_overlay_report(const spr_overlay *o, FILE *f)
{
    fprintf(f, "sprites_a_frame=18\nsprite_phase_frames=%d\nppa_ready=%d\nppa_errors=%lu\nppa_last_error=%ld\n"
               "ppa_fallback_frames=%lu\ntile_queue_refused=%lu\n", SPR_PHASE, o->ppa_ready, (unsigned long)o->ppa_errors,
            (long)(int32_t)o->last_error, (unsigned long)o->ppa_fallback_frames, (unsigned long)o->queue_refused);
    for (int m = 0; m < SPR_MODES; m++) {
        double n = (double)o->frames[m];
        fprintf(f, "%s_frames=%lu\n%s_mean_frame_us=%.1f\n%s_max_frame_us=%lu\n%s_mean_sprite_us=%.1f\n%s_fps=%.2f\n",
                spr_mode_name[m], (unsigned long)o->frames[m], spr_mode_name[m], n ? o->frame_us[m] / n : 0,
                spr_mode_name[m], (unsigned long)o->max_frame_us[m], spr_mode_name[m], n ? o->sprite_us[m] / n : 0,
                spr_mode_name[m], o->frame_us[m] ? n * 1e6 / (double)o->frame_us[m] : 0);
    }
}

#endif
