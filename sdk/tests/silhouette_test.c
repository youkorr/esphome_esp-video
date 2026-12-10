/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * aa = 2, the silhouettes smoothed: a ball over a plain background. Only pixels on
 * the ball's outline change, a thin ring of them; the ball's inside and the
 * background stay exactly as drawn; one thread and two give one picture; the
 * stride's padding is never written; aa = 0 is untouched by the change. */
#include "e3d.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum { W = 160, H = 96, S = W + 4 };

static void frame(e3d_t *e, e3d_mesh *ball, uint16_t *fb, int aa)
{
    for (int i = 0; i < S * H; i++) fb[i] = 0x1234;
    e3d_params_get(e)->aa = (uint8_t)aa;
    e3d_params_get(e)->clear_rgb565 = 0x0008;
    e3d_params_get(e)->shadows = false;
    *e3d_cam(e) = (e3d_camera){ .pos = { 0, 0, 0 } };
    e3d_begin(e, fb, S);
    e3d_object o;
    e3d_object_init(&o, ball);
    e3d_move(&o.m, 400, 0, 0);
    o.flags = E3D_NO_SHADOW;
    e3d_draw(e, &o);
    e3d_end(e);
}

int main(void)
{
    static uint16_t a[S * H], b[S * H], c[S * H];
    e3d_mesh *ball = e3d_mesh_sphere(90, 24, 16, 230, 120, 60);
    e3d_t *e1 = e3d_create(W, H, 1), *e2 = e3d_create(W, H, 2);
    CHECK(ball && e1 && e2);
    frame(e1, ball, a, 0);
    frame(e1, ball, b, 2);
    frame(e2, ball, c, 2);
    CHECK(memcmp(b, c, sizeof b) == 0);
    int changed = 0, ball_px = 0, far = 0;
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) {
            int i = y * S + x;
            if (x >= W) { CHECK(b[i] == 0x1234); continue; }
            ball_px += a[i] != 0x0008;
            if (a[i] == b[i]) continue;
            changed++;
            /* a changed pixel has the background and the ball both within one pixel of it */
            int bg = 0, fg = 0;
            for (int dy = -1; dy <= 1; dy++)
                for (int dx = -1; dx <= 1; dx++) {
                    int xx = x + dx, yy = y + dy;
                    if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
                    if (a[yy * S + xx] == 0x0008) bg++; else fg++;
                }
            far += !(bg && fg);
        }
    CHECK(changed > 20 && changed < ball_px / 3 && far == 0);
    printf("silhouettes: %d of %d ball pixels changed, all on the outline, one = two threads, padding untouched: OK\n",
           changed, ball_px);
    e3d_destroy(e1); e3d_destroy(e2); e3d_mesh_free(ball);
    return 0;
}
