/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * Neon Duel: a fighter and Gil's Space Karting kart racing side by side down the
 * Neon R13 tunnel, the fighter shooting the rings ahead. The fighter is drawn
 * after a dark angular concept: pointed hull, layered swept wings, pods, orange
 * light strips. Its hull is smoothed along its length (Catmull-Rom between
 * stations) and its cross-sections are superellipses; the
 * kart is Gil's own model (builder.inc), made rounder by e3d_mesh_subdivide,
 * which keeps its boxes and its painted edges sharp. */
#include "e3d_shape.h"
#include "builder.inc"

typedef struct { e3d_mesh *fighter, *lights, *kart, *kart_flame; } duel_assets;

/* The fighter, after the dark angular one of the reference picture, made an
 * interceptor: a needle nose with canards, a hull widening into two big engines,
 * sharply swept wings whose tips turn down, a smaller raised wing above each,
 * twin antennas, orange-red light strips. Nose along +x, about 6.6 long and 5.2
 * across. Its lights are a second mesh, drawn unlit, and its afterburners a third. */
static const uint32_t F_TOP = 0x323b47, F_BOT = 0x161c23, F_PANEL = 0x6f7d8c, F_EDGE = 0xa3afbb,
                      F_DARK = 0x0d1116, F_GLOW = 0xff5a1e, F_COCKPIT = 0xbfe6ff;

static e3d_mesh *duel_fighter(void)
{
    gb_reset();
    /* hull: x, centre y, half height, half width; a needle in front, wide at the engines */
    static const float hull[][4] = {
        { 3.6f, -0.1f, 0.015f, 0.015f }, { 2.9f, -0.08f, 0.09f, 0.11f }, { 2.0f, -0.04f, 0.18f, 0.22f },
        { 1.0f, 0.f, 0.27f, 0.36f },     { 0.f, 0.f, 0.32f, 0.5f },      { -1.2f, 0.f, 0.33f, 0.72f },
        { -2.2f, 0.f, 0.3f, 0.78f },     { -2.9f, 0.f, 0.26f, 0.74f } };
    gb_hull(hull, 8, 2, 12, 3.4f, F_TOP, F_BOT, F_PANEL, 0, F_DARK);
    /* the canopy: a low dark blade, well forward */
    static const float canopy[][4] = {
        { 2.1f, 0.12f, 0.02f, 0.04f }, { 1.5f, 0.22f, 0.11f, 0.15f }, { 0.7f, 0.29f, 0.14f, 0.19f },
        { -0.1f, 0.28f, 0.1f, 0.15f }, { -0.7f, 0.25f, 0.02f, 0.05f } };
    gb_hull(canopy, 5, 2, 8, 3.f, 0x1f2833, F_DARK, 0, 0, 0);
    for (int s = -1; s <= 1; s += 2) {
        /* canards */
        gb_wing(1.9f, 1.25f, 1.35f, 1.05f, s * 0.22f, s * 0.95f, -0.02f, 0.07f, 1, F_PANEL, F_BOT, F_EDGE);
        /* the main wing, sharply swept, from the engine's side */
        gb_wing(0.2f, -2.2f, -1.9f, -2.65f, s * 0.7f, s * 2.25f, -0.1f, 0.2f, 1, F_PANEL, F_BOT, F_EDGE);
        /* its tip, turned down */
        e3d_mat m, r;
        e3d_move(&m, 0, -0.1f, s * 2.25f);
        e3d_rotate(&r, (float)s * 35.f, 0, 0);
        e3d_mul(&m, &r);
        gb_tf(&m);
        gb_wing(-1.9f, -2.65f, -2.4f, -2.85f, 0.f, s * 0.6f, 0.f, 0.07f, 1, F_GLOW, F_GLOW, F_GLOW);
        gb_tf(NULL);
        /* the upper wing, smaller, raised steeply */
        e3d_move(&m, 0, 0.24f, s * 0.6f);
        e3d_rotate(&r, (float)-s * 32.f, 0, 0);
        e3d_mul(&m, &r);
        gb_tf(&m);
        gb_wing(-0.6f, -2.3f, -2.0f, -2.75f, 0.f, s * 1.45f, 0.f, 0.13f, 1, F_TOP, F_BOT, F_EDGE);
        gb_tf(NULL);
        /* an antenna at the back, leaning out */
        e3d_move(&m, 0, 0.2f, s * 0.3f);
        e3d_rotate(&r, (float)s * 10.f, 0, 0);
        e3d_mul(&m, &r);
        gb_tf(&m);
        gb_wing(-1.6f, -2.3f, -2.55f, -2.7f, 0.f, 0.95f, 0.f, 0.05f, 2, F_PANEL, F_PANEL, F_EDGE);
        gb_tf(NULL);
        /* an engine at the hull's flank: a round nozzle, dark inside */
        e3d_move(&m, 0, -0.04f, s * 0.48f);
        gb_tf(&m);
        static const float eng[][4] = {
            { -0.6f, 0.f, 0.06f, 0.06f }, { -1.2f, 0.f, 0.24f, 0.24f }, { -2.5f, 0.f, 0.27f, 0.27f },
            { -3.0f, 0.f, 0.25f, 0.25f }, { -3.15f, 0.f, 0.21f, 0.21f } };
        gb_hull(eng, 5, 2, 10, 2.4f, F_PANEL, F_TOP, 0, 0, 0x2a0d05);
        gb_tf(NULL);
    }
    return gb_bake(35.f);
}

/* thin slab at height y, from (x0, z0) to (x1, z1), w wide, as a light strip */
static void duel_strip(float x0, float z0, float x1, float z1, float y, float w, uint32_t col)
{
    float dx = x1 - x0, dz = z1 - z0, l = sqrtf(dx * dx + dz * dz);
    float nx = -dz / l * w * 0.5f, nz = dx / l * w * 0.5f;
    int a = gb_v(x0 + nx, y, z0 + nz), b = gb_v(x1 + nx, y, z1 + nz), c = gb_v(x1 - nx, y, z1 - nz),
        d = gb_v(x0 - nx, y, z0 - nz);
    float below[3] = { (x0 + x1) * 0.5f, y - 1.f, (z0 + z1) * 0.5f }, above[3] = { below[0], y + 1.f, below[2] };
    gb_quad(a, b, c, d, col, below);
    int e = gb_v(x0 + nx, y - 0.002f, z0 + nz), f = gb_v(x1 + nx, y - 0.002f, z1 + nz),
        g = gb_v(x1 - nx, y - 0.002f, z1 - nz), h = gb_v(x0 - nx, y - 0.002f, z0 - nz);
    gb_quad(e, f, g, h, col, above);
}

/* the lights: strips along the wings' trailing edges and the hull, the cockpit's
 * light, a light in each nozzle */
static e3d_mesh *duel_fighter_lights(void)
{
    gb_reset();
    for (int s = -1; s <= 1; s += 2) {
        duel_strip(-1.15f, s * 0.95f, -2.0f, s * 2.15f, 0.015f, 0.06f, F_GLOW);
        duel_strip(-1.15f, s * 0.95f, -2.0f, s * 2.15f, -0.215f, 0.06f, F_GLOW);
        duel_strip(1.6f, s * 0.21f, 0.2f, s * 0.44f, 0.21f, 0.04f, F_GLOW);
        gb_sphere(-3.1f, -0.04f, s * 0.48f, 0.17f, 8, 4, 0xffd8a0, 0xffd8a0);   /* the nozzle's fire */
    }
    gb_sphere(1.55f, 0.27f, 0.f, 0.08f, 8, 4, F_COCKPIT, F_COCKPIT);
    gb_sphere(3.35f, -0.1f, 0.f, 0.05f, 6, 3, 0xffb07a, 0xffb07a);
    return gb_bake(80.f);
}

/* Gil's kart (make_kart in game/spacekarting/kart.c), as he builds it, in VEXA's colours */
static e3d_mesh *duel_kart(void)
{
    const uint32_t body = 0xE8701C, dark = 0x5A2A10, accent = 0xF4F4F4, suit = 0x2A2E38, helmet = 0xF0F0F0;
    gb_reset();
    {
        static const float xs[6] = { 1.9f, 1.5f, 0.6f, -0.6f, -1.5f, -1.8f };
        static const float rs[6] = { 0.12f, 0.42f, 0.62f, 0.66f, 0.6f, 0.5f };
        static const float yc[6] = { -0.05f, 0.0f, 0.05f, 0.08f, 0.08f, 0.08f };
        gb_round(xs, rs, yc, 6, 8, 0.6f, body, dark, accent, 0, dark);
    }
    for (int sx = -1; sx <= 1; sx += 2)
        for (int sz = -1; sz <= 1; sz += 2) {
            float cx = sx > 0 ? 1.05f : -1.05f, cz = (float)sz * 1.02f;
            float xs[3] = { cx + 0.5f, cx, cx - 0.55f }, rs[3] = { 0.12f, 0.3f, 0.26f }, yc[3] = { -0.12f, -0.12f, -0.12f };
            e3d_mat m;
            e3d_move(&m, 0, 0, cz);
            gb_tf(&m);
            gb_round(xs, rs, yc, 3, 6, 1.f, dark, gb_shade(dark, 0.7f), accent, 0, 0x30D0FF);
            gb_tf(NULL);
            gb_box(cx - 0.15f, -0.08f, sz > 0 ? 0.5f : -0.85f, cx + 0.15f, 0.04f, sz > 0 ? 0.85f : -0.5f, dark);
        }
    gb_box(-1.85f, 0.05f, -0.42f, -1.15f, 0.62f, 0.42f, gb_shade(dark, 1.2f));
    {
        float xs[2] = { -1.85f, -2.15f }, rs[2] = { 0.32f, 0.26f }, yc[2] = { 0.33f, 0.33f };
        gb_round(xs, rs, yc, 2, 6, 1.f, 0x505458, 0x404448, 0, 0, 0x181818);
    }
    {
        static const float fin[4][2] = { { -1.1f, 0.6f }, { -1.75f, 1.25f }, { -2.05f, 1.25f }, { -1.85f, 0.6f } };
        const uint32_t fc[4] = { accent, accent, accent, accent };
        gb_prism(fin, 4, -0.05f, 0.05f, fc, accent);
        gb_box(-2.05f, 1.15f, -0.7f, -1.7f, 1.25f, 0.7f, body);
    }
    gb_box(-0.75f, 0.35f, -0.36f, -0.25f, 0.75f, 0.36f, suit);
    gb_sphere(-0.48f, 1.0f, 0, 0.3f, 8, 5, helmet, gb_shade(helmet, 0.9f));
    gb_box(-0.3f, 0.92f, -0.2f, -0.17f, 1.08f, 0.2f, 0x182838);
    {
        static const float ws[3][2] = { { 0.25f, 0.42f }, { -0.1f, 0.78f }, { -0.15f, 0.42f } };
        const uint32_t wc[3] = { 0x8CC8E8, 0x8CC8E8, 0x8CC8E8 };
        gb_prism(ws, 3, -0.42f, 0.42f, wc, 0x6CA8C8);
    }
    return gb_bake(35.f);
}

static e3d_mesh *duel_flame(void)
{
    gb_reset();
    static const float xs[3] = { 0, -1.0f, -2.4f }, rs[3] = { 0.3f, 0.22f, 0.02f }, yc[3] = { 0, 0, 0 };
    gb_round(xs, rs, yc, 3, 6, 1.f, 0xFFFFFF, 0xFFFFFF, 0, 0, 0);
    return gb_bake(80.f);
}

/* subdivided once when DUEL_SMOOTH is 1, four times the triangles, to see on the
 * panel what e3d_mesh_subdivide buys and costs; the models as they are by default */
#ifndef DUEL_SMOOTH
#define DUEL_SMOOTH 0
#endif
static e3d_mesh *duel_smooth(e3d_mesh *m, float crease)
{
    if (!m || !DUEL_SMOOTH)
        return m;
    e3d_mesh *s = e3d_mesh_subdivide(m, crease);
    if (!s)
        return m;   /* too large or no memory: the model as it is */
    e3d_mesh_free(m);
    return s;
}

static bool duel_open(duel_assets *d)
{
    memset(d, 0, sizeof *d);
    if (!gb_init())
        return false;
    d->fighter = duel_smooth(duel_fighter(), 35.f);
    d->lights = duel_fighter_lights();
    d->kart = duel_smooth(duel_kart(), 35.f);
    d->kart_flame = duel_flame();
    gb_free();
    return d->fighter && d->lights && d->kart && d->kart_flame;
}
static void duel_close(duel_assets *d)
{
    e3d_mesh_free(d->fighter);
    e3d_mesh_free(d->lights);
    e3d_mesh_free(d->kart);
    e3d_mesh_free(d->kart_flame);
    memset(d, 0, sizeof *d);
}

/* The same race as combat(): the ring ahead, a laser, the explosion; the fighter
 * in R13's ship's place, Gil's kart racing on the floor beside it. */
static void duel(e3d_t *e, const r13_assets *a, const duel_assets *d, int frame)
{
    int phase = frame % 100, cycle = frame / 100;
    float tx = 24.f - phase * .095f, ty = .12f, tz = 1.6f * sinf(cycle * 1.73f + .5f);
    const float ship_x = 7.6f;
    /* a weave: the bank follows the turn, as an aircraft's does */
    float sz = -0.75f + .8f * sinf(frame * .03f), sy = -1.0f + .12f * sinf(frame * .047f);
    float roll = -38.f * cosf(frame * .03f), yaw = 7.f * cosf(frame * .03f);
    e3d_mat ship_model, rr, sc;
    e3d_move(&ship_model, ship_x, sy, sz);
    e3d_rotate(&rr, roll, yaw, -4.f);
    e3d_mul(&ship_model, &rr);
    e3d_scale(&sc, .6f, .6f, .6f);
    e3d_mul(&ship_model, &sc);
    {
        e3d_object o;
        e3d_object_init(&o, d->fighter);
        o.m = ship_model;
        o.flags = E3D_NO_SHADOW;
        e3d_draw(e, &o);
        e3d_object_init(&o, d->lights);   /* its lights, unlit, with the same matrix */
        o.m = ship_model;
        o.flags = E3D_NO_SHADOW | E3D_UNLIT | E3D_DOUBLE_SIDED;
        e3d_draw(e, &o);
    }
    /* the afterburners: a flame out of each nozzle, flickering */
    for (int j = -1; j <= 1; j += 2) {
        e3d_mat f = ship_model, t;
        e3d_move(&t, -3.1f, -0.04f, j * 0.48f);
        e3d_mul(&f, &t);
        e3d_scale(&t, .8f + .25f * sinf(frame * .9f + j * 1.7f), .7f, .7f);
        e3d_mul(&f, &t);
        e3d_object fo;
        e3d_object_init(&fo, d->kart_flame);
        fo.m = f;
        fo.color = (frame / 3 + j) & 1 ? 0x8fd8ff : 0xffb060;
        fo.flags = E3D_UNLIT | E3D_NO_SHADOW | E3D_FLAT;
        e3d_draw(e, &fo);
    }
    /* Gil's kart on the floor, the other side, a little behind, swaying */
    {
        float kx = 7.0f + .6f * sinf(frame * .017f), kz = 2.05f + .3f * sinf(frame * .031f + 1.f);
        float head = 6.f * sinf(frame * .031f);
        e3d_object o;
        e3d_object_init(&o, d->kart);
        e3d_mat r, s;
        e3d_move(&o.m, kx, -1.86f, kz);
        e3d_rotate(&r, 0, head, 0);
        e3d_scale(&s, .55f, .55f, .55f);
        e3d_mul(&o.m, &r);
        e3d_mul(&o.m, &s);
        o.flags = E3D_NO_SHADOW;
        e3d_draw(e, &o);
        e3d_mat f = o.m, t;
        e3d_move(&t, -2.1f, 0.33f, 0.f);
        e3d_mul(&f, &t);
        e3d_scale(&t, .85f + .2f * sinf(frame * .7f), .75f, .75f);
        e3d_mul(&f, &t);
        e3d_object fo;
        e3d_object_init(&fo, d->kart_flame);
        fo.m = f;
        fo.color = 0xFFD070;
        fo.flags = E3D_UNLIT | E3D_NO_SHADOW | E3D_FLAT;
        e3d_draw(e, &fo);
    }
    if (phase < 50) {
        object(e, a->ring, tx, ty, tz, 1, 1, 1, frame * 2.f, 0, -1);
        object(e, a->spark, tx, ty, tz, .28f, .28f, .28f, 0, E3D_UNLIT, 0xffcb45);
    }
    if (phase >= 36 && phase < 50) {
        float muzzle[3] = { 3.6f, -0.1f, 0.f }, target[3] = { tx, ty, tz };
        e3d_apply(&ship_model, muzzle);
        float f = (phase - 36) / 13.f, back = fmaxf(0.f, f - .24f);
        float p[3], q[3];
        for (int j = 0; j < 3; ++j) {
            p[j] = muzzle[j] + (target[j] - muzzle[j]) * back;
            q[j] = muzzle[j] + (target[j] - muzzle[j]) * f;
        }
        laser(e, a->beam, p, q);
    }
    if (phase >= 50 && phase < 77) {
        float age = (phase - 50) / 27.f, ex = 24.f - 49 * .095f;
        float size = .22f + age * 1.35f;
        int red = 255 - (int)(age * 85), green = 220 - (int)(age * 155), blue = 100 - (int)(age * 90);
        int32_t col = (red << 16) | (green << 8) | blue;
        if (age < .38f)
            object(e, a->spark, ex, ty, tz, size, size, size, 0, E3D_UNLIT, col);
        object(e, a->ring, ex, ty, tz, .25f, size, size, frame * 3.f, E3D_UNLIT, col);
        for (int i = 0; i < 8; ++i) {
            float angle = i * .7853981634f + cycle * .31f, dd = .2f + age * 2.15f;
            float r = .13f * (1.f - age) + .025f;
            object(e, a->spark, ex + age * (i % 3 - 1), ty + dd * cosf(angle), tz + dd * sinf(angle), r, r, r, 0,
                   E3D_UNLIT, col);
        }
    }
}
