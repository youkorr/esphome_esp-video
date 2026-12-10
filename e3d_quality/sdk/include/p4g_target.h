/* Portable RGB565 frame-target interface. Single producer, RGB565.
 * A renderer owns writable pixels only between begin and end. Backend
 * owns submission lifetime; end invalidates the borrow even on error.
 * No global state, allocation, graphics engine or ESP-IDF dependency. */
#ifndef P4G_TARGET_H
#define P4G_TARGET_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

typedef struct {
    uint16_t *(*acquire)(void *ctx, int *stride);
    int (*submit)(void *ctx);
} p4g_ops;

typedef struct {
    const p4g_ops *ops;
    void *ctx;
    int w, h, stride;
    uint16_t *pixels;
    bool active;
} p4g_target;

static inline bool p4g_begin(p4g_target *t)
{
    if (!t || !t->ops || !t->ops->acquire || !t->ops->submit ||
        t->active || t->w <= 0 || t->h <= 0) return false;
    int stride = 0;
    uint16_t *p = t->ops->acquire(t->ctx, &stride);
    if (!p || stride < t->w) return false;
    t->pixels = p;
    t->stride = stride;
    t->active = true;
    return true;
}

/* Source is borrowed only for this call: suitable for reusable a3d strips.
 * Reject invalid rectangles, never clip silently. Parallel callers must
 * write disjoint rows and finish before end. Source must not overlap target. */
static inline bool p4g_tile(p4g_target *t, const uint16_t *src, int src_stride,
                            int x, int y, int w, int h)
{
    if (!t || !t->active || !src || x < 0 || y < 0 || w <= 0 || h <= 0 ||
        src_stride < w || x > t->w || y > t->h || w > t->w - x || h > t->h - y)
        return false;
    for (int i = 0; i < h; ++i)
        memcpy(t->pixels + (size_t)(y + i) * t->stride + x,
               src + (size_t)i * src_stride, (size_t)w * sizeof(uint16_t));
    return true;
}

static inline void p4g_cancel(p4g_target *t)
{
    if (!t) return;
    t->active = false;
    t->pixels = NULL;
    t->stride = 0;
}

static inline int p4g_end(p4g_target *t)
{
    if (!t || !t->active) return -1;
    p4g_cancel(t);
    return t->ops->submit(t->ctx);
}
#endif
