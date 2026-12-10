/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * The smallest whole frame: a floor, three lit balls and a glowing orb sprite
 * over them, drawn by e3d and e3d_sprite into any RGB565 buffer. Used by the
 * ESP-IDF example (examples/idf) and by the host test. */
#ifndef HELLO_SCENE_H
#define HELLO_SCENE_H
#include "e3d.h"
#include "e3d_sprite.h"
#include "../sprite_demo/assets/orb_rgba.h"
#include <math.h>
#include <stdlib.h>

#define HELLO_W 400
#define HELLO_H 240

typedef struct {
    e3d_t *e;
    e3d_mesh *floor, *ball;
    e3d_sprite orb;
} hello_scene;

static inline void hello_free(hello_scene *h)
{
    if (!h) return;
    if (h->e) e3d_destroy(h->e);
    if (h->floor) e3d_mesh_free(h->floor);
    if (h->ball) e3d_mesh_free(h->ball);
    free(h);
}

static inline hello_scene *hello_create(int threads)
{
    hello_scene *h = calloc(1, sizeof *h);
    if (!h) return NULL;
    h->e = e3d_create(HELLO_W, HELLO_H, threads);
    h->floor = e3d_mesh_floor(0, -500, 1100, 500, 0, 16, 0xD8D0B8, 0x506070);
    h->ball = e3d_mesh_sphere(60, 24, 16, 230, 90, 60);
    if (!h->e || !h->floor || !h->ball || !e3d_sprite_from_blob(&h->orb, orb_rgba, sizeof orb_rgba)) {
        hello_free(h);
        return NULL;
    }
    *e3d_cam(h->e) = (e3d_camera){ .pos = { -160, 300, 0 }, .pitch = -22 };
    return h;
}

static inline void hello_draw(hello_scene *h, uint16_t *fb, int stride, unsigned frame)
{
    e3d_begin(h->e, fb, stride);
    e3d_object o;
    e3d_object_init(&o, h->floor);
    e3d_draw(h->e, &o);
    for (int i = 0; i < 3; i++) {
        float a = (float)frame * 0.03f + (float)i * 2.094f;
        e3d_object_init(&o, h->ball);
        e3d_move(&o.m, 520.f + 220.f * cosf(a), 70.f + 40.f * fabsf(sinf(a * 2.f)), 220.f * sinf(a));
        e3d_draw(h->e, &o);
    }
    e3d_end(h->e);
    int x = (int)(frame * 3 % (HELLO_W - 48)), y = 20 + (int)(frame % 60);
    e3d_sprite_draw(fb, stride, HELLO_W, HELLO_H, x, y, &h->orb);
    e3d_text(fb, stride, HELLO_W, HELLO_H, 8, 8, "E3D + SPRITES", 0xFFFF, 1);
}
#endif
