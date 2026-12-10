/* PAPP backend for ESP32-P4 3D SDK. Owns one two-buffer surface.
 * Caller must finish all CPU drawing before PPA operations; no parallel
 * PPA and CPU writes into the same target. Destruction drains compositor. */
#ifndef P4G_PAPP_H
#define P4G_PAPP_H
#include "papp/papp.h"
#include "p4g_target.h"

typedef struct {
    p4g_target target;
    papp_surface_t *surface;
} p4g_papp;

static inline uint16_t *p4g_papp_acquire(void *ctx, int *stride)
{
    return (uint16_t *)papp_disp_lock((papp_surface_t *)ctx, stride);
}
static inline int p4g_papp_submit(void *ctx)
{
    return papp_disp_present((papp_surface_t *)ctx);
}
static inline bool p4g_papp_open(p4g_papp *p, int w, int h, uint8_t scale)
{
    static const p4g_ops ops = {p4g_papp_acquire, p4g_papp_submit};
    if (!p || p->surface || w <= 0 || h <= 0 || w > 4096 || h > 4096)
        return false;
    papp_surface_cfg_t cfg = { .width = w, .height = h,
        .format = PAPP_PIXFMT_RGB565, .scale = scale, .buffers = 2 };
    p->surface = papp_disp_surface_create(&cfg);
    if (!p->surface) return false;
    p->target = (p4g_target){ .ops = &ops, .ctx = p->surface, .w = w, .h = h };
    return true;
}
static inline int p4g_papp_sprite(p4g_papp *p, const papp_blit_t *b)
{
    if (!p || !p->surface || !p->target.active || !b) return -1;
    return papp_disp_blit(p->surface, b);
}
static inline void p4g_papp_close(p4g_papp *p)
{
    if (!p) return;
    p4g_cancel(&p->target);
    if (p->surface) papp_disp_surface_destroy(p->surface);
    p->surface = NULL;
    p->target = (p4g_target){0};
}
#endif
