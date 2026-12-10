/* Small opaque, high-contrast FPS HUD for native RGB565 game surfaces. */
#ifndef ORTHO_FPS_HUD_H
#define ORTHO_FPS_HUD_H
#include <stdint.h>
#include <stdbool.h>

static inline void p4g_draw_fps(uint16_t *dst, int stride, int w, int h,
                                 unsigned fps, bool valid)
{
    /* 5x7 glyphs; explicit FPS label, two digits, and startup dashes. */
    static const uint8_t glyph[14][7] = {
        {31,16,16,30,16,16,16}, {30,17,17,30,16,16,16},
        {15,16,16,14,1,1,30},
        {14,17,19,21,25,17,14}, {4,12,4,4,4,4,14},
        {14,17,1,2,4,8,31}, {30,1,1,14,1,1,30},
        {2,6,10,18,31,2,2}, {31,16,16,30,1,1,30},
        {14,16,16,30,17,17,14}, {31,1,2,4,8,8,8},
        {14,17,17,14,17,17,14}, {14,17,17,15,1,1,14},
        {0,0,0,31,0,0,0}
    };
    if (!dst || stride < w || w < 40 || h < 12) return;
    const int scale = (w >= 160 && h >= 50) ? 2 : 1;
    const int pad = 2, bw = 34 * scale + 2 * pad, bh = 7 * scale + 2 * pad;
    if (w < bw + 4 || h < bh + 4) return;
    const int ox = w - bw - 3, oy = 3;
    if (fps > 99) fps = 99;
    const unsigned ids[] = {0, 1, 2, valid ? 3 + fps / 10 : 13,
                            valid ? 3 + fps % 10 : 13};
    const int cols[] = {0, 6, 12, 21, 27};
    for (int y = 0; y < bh; ++y)
        for (int x = 0; x < bw; ++x)
            dst[(oy + y) * stride + ox + x] = 0;
    for (int i = 0; i < 5; ++i)
        for (int y = 0; y < 7; ++y)
            for (int x = 0; x < 5; ++x)
                if (glyph[ids[i]][y] & (16u >> x))
                    for (int dy = 0; dy < scale; ++dy)
                        for (int dx = 0; dx < scale; ++dx)
                            dst[(oy + pad + y * scale + dy) * stride +
                                ox + pad + (cols[i] + x) * scale + dx] = 0xffff;
}
#endif
