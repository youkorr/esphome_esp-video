/*
 * SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * e3d_mesh_subdivide, see include/e3d_shape.h. Included at the end of e3d.c, so
 * the build lists that name the engine's sources one by one need nothing new.
 */
#include "e3d_shape.h"

typedef struct { uint32_t key; int at; } shp_half;   /* edge {lo, hi} and tri * 3 + k */

static int shp_cmp(const void *a, const void *b)
{
    uint32_t x = ((const shp_half *)a)->key, y = ((const shp_half *)b)->key;
    return x < y ? -1 : x > y;
}

e3d_mesh *e3d_mesh_subdivide(const e3d_mesh *m, float crease_deg)
{
    if (!m || m->ntris <= 0)
        return NULL;
    int nv = m->nverts, nt = m->ntris;
    if ((long)nt * 4 > 21845)
        return NULL;
    shp_half *h = malloc(sizeof(*h) * (size_t)nt * 3);
    int *edge_of = malloc(sizeof(int) * (size_t)nt * 3);     /* tri * 3 + k: the edge from v[k] to v[k+1] */
    float (*fn)[3] = malloc(sizeof(*fn) * (size_t)nt);
    if (!h || !edge_of || !fn) {
        free(h); free(edge_of); free(fn);
        return NULL;
    }
    for (int t = 0; t < nt; t++) {
        const e3d_tri *tr = &m->tris[t];
        for (int k = 0; k < 3; k++) {
            uint32_t a = tr->v[k], b = tr->v[(k + 1) % 3];
            h[t * 3 + k].key = a < b ? a << 16 | b : b << 16 | a;
            h[t * 3 + k].at = t * 3 + k;
        }
        face_normal(m, tr, fn[t]);
        float l = sqrtf(fn[t][0] * fn[t][0] + fn[t][1] * fn[t][1] + fn[t][2] * fn[t][2]);
        if (l > 0)
            for (int k = 0; k < 3; k++)
                fn[t][k] /= l;
    }
    qsort(h, (size_t)nt * 3, sizeof(*h), shp_cmp);
    /* the unique edges: first half-edge and how many share it */
    int ne = 0;
    int *e_first = malloc(sizeof(int) * (size_t)nt * 3), *e_count = malloc(sizeof(int) * (size_t)nt * 3);
    if (!e_first || !e_count) {
        free(h); free(edge_of); free(fn); free(e_first); free(e_count);
        return NULL;
    }
    for (int i = 0; i < nt * 3; i++) {
        if (i == 0 || h[i].key != h[i - 1].key) {
            e_first[ne] = i;
            e_count[ne] = 0;
            ne++;
        }
        e_count[ne - 1]++;
        edge_of[h[i].at] = ne - 1;
    }
    if ((long)nv + ne > 65535) {
        free(h); free(edge_of); free(fn); free(e_first); free(e_count);
        return NULL;
    }
    e3d_mesh *o = e3d_mesh_create(nv + ne, nt * 4);
    uint8_t *sharp = malloc((size_t)ne);
    float (*sum)[3] = calloc((size_t)nv, sizeof(*sum)), (*ssum)[3] = calloc((size_t)nv, sizeof(*ssum));
    int *nn = calloc((size_t)nv, sizeof(int)), *ns = calloc((size_t)nv, sizeof(int));
    if (!o || !sharp || !sum || !ssum || !nn || !ns) {
        e3d_mesh_free(o);
        free(h); free(edge_of); free(fn); free(e_first); free(e_count);
        free(sharp); free(sum); free(ssum); free(nn); free(ns);
        return NULL;
    }
    float cos_crease = cosf(crease_deg * 3.14159265f / 180.f);
    for (int e = 0; e < ne; e++) {
        const shp_half *f = &h[e_first[e]];
        int a = (int)(f->key >> 16), b = (int)(f->key & 0xFFFF);
        bool s = e_count[e] != 2;
        if (!s) {
            int t0 = f[0].at / 3, t1 = f[1].at / 3;
            const e3d_tri *x = &m->tris[t0], *y = &m->tris[t1];
            s = fn[t0][0] * fn[t1][0] + fn[t0][1] * fn[t1][1] + fn[t0][2] * fn[t1][2] < cos_crease ||
                x->r != y->r || x->g != y->g || x->b != y->b;
        }
        sharp[e] = s;
        float *pa = m->pos[a], *pb = m->pos[b], *q = o->pos[nv + e];
        if (s) {
            for (int k = 0; k < 3; k++)
                q[k] = (pa[k] + pb[k]) * 0.5f;
        } else {
            /* the two corners opposite the edge */
            int c0 = m->tris[f[0].at / 3].v[(f[0].at % 3 + 2) % 3], c1 = m->tris[f[1].at / 3].v[(f[1].at % 3 + 2) % 3];
            for (int k = 0; k < 3; k++)
                q[k] = 0.375f * (pa[k] + pb[k]) + 0.125f * (m->pos[c0][k] + m->pos[c1][k]);
        }
        for (int k = 0; k < 3; k++) {
            sum[a][k] += pb[k];
            sum[b][k] += pa[k];
            if (s) {
                ssum[a][k] += pb[k];
                ssum[b][k] += pa[k];
            }
        }
        nn[a]++; nn[b]++;
        if (s) { ns[a]++; ns[b]++; }
    }
    for (int v = 0; v < nv; v++) {
        const float *p = m->pos[v];
        float *q = o->pos[v];
        if (ns[v] == 0 && nn[v] >= 3) {           /* smooth: Loop's mask (Warren's weights) */
            float beta = nn[v] == 3 ? 3.f / 16.f : 3.f / (8.f * (float)nn[v]);
            for (int k = 0; k < 3; k++)
                q[k] = (1.f - (float)nn[v] * beta) * p[k] + beta * sum[v][k];
        } else if (ns[v] == 2) {                    /* on a crease: along it only */
            for (int k = 0; k < 3; k++)
                q[k] = 0.75f * p[k] + 0.125f * ssum[v][k];
        } else {                                    /* a corner, or a dart: it stays */
            for (int k = 0; k < 3; k++)
                q[k] = p[k];
        }
    }
    for (int t = 0; t < nt; t++) {
        const e3d_tri *tr = &m->tris[t];
        int a = tr->v[0], b = tr->v[1], c = tr->v[2];
        int ab = nv + edge_of[t * 3], bc = nv + edge_of[t * 3 + 1], ca = nv + edge_of[t * 3 + 2];
        const int q[4][3] = { { a, ab, ca }, { ab, b, bc }, { ca, bc, c }, { ab, bc, ca } };
        for (int i = 0; i < 4; i++) {
            e3d_tri *d = &o->tris[t * 4 + i];
            for (int k = 0; k < 3; k++)
                d->v[k] = (uint16_t)q[i][k];
            d->r = tr->r; d->g = tr->g; d->b = tr->b;
        }
    }
    free(h); free(edge_of); free(fn); free(e_first); free(e_count);
    free(sharp); free(sum); free(ssum); free(nn); free(ns);
    e3d_mesh_finish(o, crease_deg);
    return o;
}
