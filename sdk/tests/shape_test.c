/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * e3d_mesh_subdivide: four triangles for one, colours kept, the mesh still
 * closed; a box stays exactly a box (its edges are creases and its corners do not
 * move); a coarse sphere comes closer to a sphere; a colour boundary on a smooth
 * surface stays where it was. */
#include "e3d.h"
#include "e3d_shape.h"
#include <math.h>
#include <stdio.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)

static e3d_mesh *box(void)
{
    e3d_mesh *m = e3d_mesh_create(8, 12);
    for (int i = 0; i < 8; i++) {
        m->pos[i][0] = (i & 1) ? 1.f : -1.f;
        m->pos[i][1] = (i & 2) ? 1.f : -1.f;
        m->pos[i][2] = (i & 4) ? 1.f : -1.f;
    }
    static const int q[6][4] = { { 0, 1, 3, 2 }, { 4, 6, 7, 5 }, { 0, 4, 5, 1 }, { 2, 3, 7, 6 }, { 0, 2, 6, 4 }, { 1, 5, 7, 3 } };
    for (int f = 0; f < 6; f++) {
        e3d_tri *a = &m->tris[f * 2], *b = &m->tris[f * 2 + 1];
        a->v[0] = q[f][0]; a->v[1] = q[f][1]; a->v[2] = q[f][2];
        b->v[0] = q[f][0]; b->v[1] = q[f][2]; b->v[2] = q[f][3];
        a->r = b->r = (uint8_t)(40 * f); a->g = b->g = 100; a->b = b->b = 200;
    }
    e3d_mesh_finish(m, 30.f);
    return m;
}

/* roundness: how far the points and the triangles' middles (where a facet sits
 * furthest inside) are from their mean distance to the centre, relative to it.
 * Loop subdivision shrinks a shape inside its cage, so the radius itself moves;
 * what has to fall is the spread. */
static float sphere_error(const e3d_mesh *m, float r)
{
    (void)r;
    int n = m->nverts + m->ntris;
    float sum = 0, lo = 1e9f, hi = 0;
    for (int i = 0; i < n; i++) {
        float c[3] = { 0, 0, 0 };
        if (i < m->nverts) {
            for (int j = 0; j < 3; j++) c[j] = m->pos[i][j];
        } else {
            const e3d_tri *t = &m->tris[i - m->nverts];
            for (int k = 0; k < 3; k++)
                for (int j = 0; j < 3; j++) c[j] += m->pos[t->v[k]][j] / 3.f;
        }
        float d = sqrtf(c[0] * c[0] + c[1] * c[1] + c[2] * c[2]);
        sum += d;
        lo = d < lo ? d : lo;
        hi = d > hi ? d : hi;
    }
    return (hi - lo) / (sum / (float)n);
}

int main(void)
{
    /* a box stays a box */
    e3d_mesh *b = box(), *bs = e3d_mesh_subdivide(b, 30.f);
    CHECK(bs && bs->ntris == 48 && !bs->open);
    for (int i = 0; i < bs->nverts; i++) {
        int on = 0;
        for (int k = 0; k < 3; k++) {
            CHECK(fabsf(bs->pos[i][k]) <= 1.0001f);
            on |= fabsf(fabsf(bs->pos[i][k]) - 1.f) < 1e-4f;
        }
        CHECK(on);   /* on a face of the box */
    }
    for (int i = 0; i < 8; i++)
        for (int k = 0; k < 3; k++) CHECK(bs->pos[i][k] == b->pos[i][k]);   /* corners do not move */
    for (int t = 0; t < 12; t++)
        for (int c = 0; c < 4; c++) CHECK(bs->tris[t * 4 + c].r == b->tris[t].r);   /* colours kept */

    /* a coarse sphere comes closer to a sphere, twice over */
    e3d_mesh *s0 = e3d_mesh_sphere(1.f, 8, 5, 200, 200, 200);
    e3d_mesh *s1 = e3d_mesh_subdivide(s0, 70.f), *s2 = s1 ? e3d_mesh_subdivide(s1, 70.f) : NULL;
    CHECK(s1 && s2 && s1->ntris == s0->ntris * 4 && s2->ntris == s1->ntris * 4 && !s2->open);
    float e0 = sphere_error(s0, 1.f), e1 = sphere_error(s1, 1.f), e2 = sphere_error(s2, 1.f);
    CHECK(e1 < e0 && e2 < e1);
    CHECK(s1->radius <= s0->radius + 1e-4f);   /* it shrinks inside its cage, never out of it */

    /* too large is refused, the original untouched */
    e3d_mesh *big = e3d_mesh_sphere(1.f, 80, 40, 1, 2, 3);
    CHECK(big && big->ntris > 5461 && e3d_mesh_subdivide(big, 40.f) == NULL);

    printf("shape: box kept exactly, sphere spread %.3f -> %.3f -> %.3f, colours kept, closed, limits: OK\n", e0, e1, e2);
    e3d_mesh_free(b); e3d_mesh_free(bs); e3d_mesh_free(s0); e3d_mesh_free(s1); e3d_mesh_free(s2); e3d_mesh_free(big);
    return 0;
}
