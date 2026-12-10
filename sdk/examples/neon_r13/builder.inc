/* SPDX-License-Identifier: MIT
 * Mesh builder, from Gil Tal's Space Karting (game/spacekarting/gfx.c in
 * giltal/ESP32_P4_3D_Engine, Copyright (c) 2026 Gil Tal, MIT; "from Gorgewing"
 * there), carried here so his kart can race in the Neon tunnel. Renamed gb_*,
 * allocated with malloc, and gb_loft_smooth / gb_wing added by youkorr (Mallow).
 *
 * A builder collects vertices and triangles, then bakes them into an e3d mesh.
 * Triangles are turned to face away from a given inside point. An optional
 * transform moves what is built (gb_tf). Nose along +x, y up, z to the right. */
#define GB_PI2 6.28318530718f
#define GB_PI 3.14159265359f
#define GB_MAX_V 6000
#define GB_MAX_T 6000
typedef struct {
    int nv, nt;
    float (*pos)[3];
    struct { uint16_t v[3]; uint32_t rgb; } *tri;
    bool use_tf;
    e3d_mat tf;
} gbuilder_t;
static gbuilder_t GB;

static uint32_t gb_shade(uint32_t c, float k)
{
    int r = (int)fminf(255.f, (float)(c >> 16) * k), g = (int)fminf(255.f, (float)((c >> 8) & 255) * k),
        b = (int)fminf(255.f, (float)(c & 255) * k);
    return ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)b;
}
static bool gb_init(void)
{
    GB.pos = malloc(sizeof(float) * 3 * GB_MAX_V);
    GB.tri = malloc(sizeof(GB.tri[0]) * GB_MAX_T);
    return GB.pos && GB.tri;
}
static void gb_free(void)
{
    free(GB.pos);
    free(GB.tri);
    GB.pos = NULL;
    GB.tri = NULL;
}
static void gb_reset(void) { GB.nv = GB.nt = 0; GB.use_tf = false; }
static void gb_tf(const e3d_mat *m)
{
    if (m) { GB.tf = *m; GB.use_tf = true; } else GB.use_tf = false;
}
static int gb_v(float x, float y, float z)
{
    if (GB.nv >= GB_MAX_V)
        return GB_MAX_V - 1;
    float v[3] = { x, y, z };
    if (GB.use_tf)
        e3d_apply(&GB.tf, v);
    GB.pos[GB.nv][0] = v[0]; GB.pos[GB.nv][1] = v[1]; GB.pos[GB.nv][2] = v[2];
    return GB.nv++;
}
/* outward from ctr: (v0 - v1) x (v2 - v1) points away from it */
static void gb_tri(int a, int b, int c, uint32_t rgb, const float ctr_in[3])
{
    if (GB.nt >= GB_MAX_T)
        return;
    float ctr[3] = { ctr_in[0], ctr_in[1], ctr_in[2] };
    if (GB.use_tf)
        e3d_apply(&GB.tf, ctr);
    float *p0 = GB.pos[a], *p1 = GB.pos[b], *p2 = GB.pos[c];
    float u[3] = { p0[0] - p1[0], p0[1] - p1[1], p0[2] - p1[2] };
    float v[3] = { p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2] };
    float n[3] = { u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0] };
    float d[3] = { (p0[0] + p1[0] + p2[0]) / 3 - ctr[0], (p0[1] + p1[1] + p2[1]) / 3 - ctr[1],
                   (p0[2] + p1[2] + p2[2]) / 3 - ctr[2] };
    if (n[0] * d[0] + n[1] * d[1] + n[2] * d[2] < 0) { int s = a; a = c; c = s; }
    GB.tri[GB.nt].v[0] = (uint16_t)a; GB.tri[GB.nt].v[1] = (uint16_t)b; GB.tri[GB.nt].v[2] = (uint16_t)c;
    GB.tri[GB.nt].rgb = rgb;
    GB.nt++;
}
static void gb_quad(int a, int b, int c, int d, uint32_t rgb, const float ctr[3])
{
    gb_tri(a, b, c, rgb, ctr);
    gb_tri(a, c, d, rgb, ctr);
}
static e3d_mesh *gb_bake(float crease)
{
    if (GB.nt == 0)
        return NULL;
    e3d_mesh *m = e3d_mesh_create(GB.nv, GB.nt);
    if (!m)
        return NULL;
    memcpy(m->pos, GB.pos, sizeof(float) * 3 * (size_t)GB.nv);
    for (int i = 0; i < GB.nt; i++) {
        e3d_tri *t = &m->tris[i];
        t->v[0] = GB.tri[i].v[0]; t->v[1] = GB.tri[i].v[1]; t->v[2] = GB.tri[i].v[2];
        t->r = (uint8_t)(GB.tri[i].rgb >> 16); t->g = (uint8_t)(GB.tri[i].rgb >> 8); t->b = (uint8_t)GB.tri[i].rgb;
    }
    e3d_mesh_finish(m, crease);
    return m;
}
/* a box (x0..x1, y0..y1, z0..z1) */
static void gb_box(float x0, float y0, float z0, float x1, float y1, float z1, uint32_t rgb)
{
    int v[8];
    for (int i = 0; i < 8; i++)
        v[i] = gb_v((i & 1) ? x1 : x0, (i & 2) ? y1 : y0, (i & 4) ? z1 : z0);
    float c[3] = { (x0 + x1) * 0.5f, (y0 + y1) * 0.5f, (z0 + z1) * 0.5f };
    gb_quad(v[0], v[1], v[3], v[2], rgb, c);
    gb_quad(v[4], v[5], v[7], v[6], rgb, c);
    gb_quad(v[0], v[1], v[5], v[4], gb_shade(rgb, 0.9f), c);
    gb_quad(v[2], v[3], v[7], v[6], gb_shade(rgb, 1.08f), c);
    gb_quad(v[0], v[2], v[6], v[4], rgb, c);
    gb_quad(v[1], v[3], v[7], v[5], rgb, c);
}
/* a prism: a convex side profile (x, y), extruded across z0..z1; side_rgb per profile edge */
static void gb_prism(const float (*p)[2], int n, float z0, float z1, const uint32_t *side_rgb, uint32_t cap_rgb)
{
    int base = GB.nv;
    float cx = 0, cy = 0;
    for (int i = 0; i < n; i++) {
        gb_v(p[i][0], p[i][1], z0);
        gb_v(p[i][0], p[i][1], z1);
        cx += p[i][0]; cy += p[i][1];
    }
    float c[3] = { cx / (float)n, cy / (float)n, (z0 + z1) * 0.5f };
    for (int i = 0; i < n; i++) {
        int j = (i + 1) % n;
        gb_quad(base + 2 * i, base + 2 * i + 1, base + 2 * j + 1, base + 2 * j, side_rgb[i], c);
    }
    for (int i = 1; i + 1 < n; i++) {
        gb_tri(base, base + 2 * i, base + 2 * (i + 1), cap_rgb, c);
        gb_tri(base + 1, base + 2 * i + 1, base + 2 * (i + 1) + 1, cap_rgb, c);
    }
}
/* a loft along x: ns stations, each a convex cross-section of k (z, y) points, joined by quads
   coloured per segment and edge (rgb[s * k + j], 0 = no face); cap0 / cap1 close the ends (0 = open) */
static void gb_loft(const float *xs, int ns, const float (*sec)[2], int k, const uint32_t *rgb, uint32_t cap0,
                    uint32_t cap1)
{
    int base = GB.nv;
    for (int st = 0; st < ns; st++)
        for (int j = 0; j < k; j++)
            gb_v(xs[st], sec[st * k + j][1], sec[st * k + j][0]);
    for (int st = 0; st + 1 < ns; st++) {
        float cy = 0, cz = 0;
        for (int j = 0; j < k; j++) {
            cy += sec[st * k + j][1] + sec[(st + 1) * k + j][1];
            cz += sec[st * k + j][0] + sec[(st + 1) * k + j][0];
        }
        float c[3] = { (xs[st] + xs[st + 1]) * 0.5f, cy / (float)(2 * k), cz / (float)(2 * k) };
        for (int j = 0; j < k; j++) {
            uint32_t col = rgb[st * k + j];
            if (!col)
                continue;
            int j1 = (j + 1) % k;
            gb_quad(base + st * k + j, base + st * k + j1, base + (st + 1) * k + j1, base + (st + 1) * k + j, col, c);
        }
    }
    for (int e = 0; e < 2; e++) {
        uint32_t col = e ? cap1 : cap0;
        if (!col)
            continue;
        int st = e ? ns - 1 : 0, o = base + st * k;
        float cy = 0, cz = 0;
        for (int j = 0; j < k; j++) { cy += sec[st * k + j][1]; cz += sec[st * k + j][0]; }
        float c[3] = { xs[st] + (e ? -1.f : 1.f) * 0.5f * (xs[0] > xs[ns - 1] ? 1.f : -1.f), cy / (float)k, cz / (float)k };
        for (int j = 1; j + 1 < k; j++)
            gb_tri(o, o + j, o + j + 1, col, c);
    }
}
/* a round loft along x: radius rs and centre height yc at each station, k sides; the upper half
   in top, the lower in bot; nose: the first segment's colour (0 = as the rest) */
#define GB_RMAX_S 40
#define GB_RMAX_K 24
static void gb_round(const float *xs, const float *rs, const float *yc, int ns, int k, float squash, uint32_t top,
                     uint32_t bot, uint32_t nose, uint32_t cap0, uint32_t cap1)
{
    static float sec[GB_RMAX_S * GB_RMAX_K][2];
    static uint32_t rgb[GB_RMAX_S * GB_RMAX_K];
    for (int st = 0; st < ns; st++)
        for (int j = 0; j < k; j++) {
            float a = GB_PI2 * (float)j / (float)k;
            sec[st * k + j][0] = rs[st] * cosf(a);
            sec[st * k + j][1] = yc[st] + rs[st] * sinf(a) * squash;
        }
    for (int st = 0; st + 1 < ns; st++)
        for (int j = 0; j < k; j++) {
            float mid = GB_PI2 * ((float)j + 0.5f) / (float)k;
            rgb[st * k + j] = (st == 0 && nose) ? nose : sinf(mid) >= 0 ? top : bot;
        }
    gb_loft(xs, ns, sec, k, rgb, cap0, cap1);
}
/* a sphere at (cx, cy, cz): slices round y alternate between colours a and b */
static void gb_sphere(float cx, float cy, float cz, float r, int sl, int st, uint32_t a, uint32_t b)
{
    int top = gb_v(cx, cy + r, cz), bot = gb_v(cx, cy - r, cz);
    int ring0 = GB.nv;
    for (int i = 1; i < st; i++) {
        float ph = GB_PI * (float)i / (float)st, y = cosf(ph) * r, rr = sinf(ph) * r;
        for (int j = 0; j < sl; j++) {
            float t = GB_PI2 * (float)j / (float)sl;
            gb_v(cx + cosf(t) * rr, cy + y, cz + sinf(t) * rr);
        }
    }
    float c[3] = { cx, cy, cz };
    for (int j = 0; j < sl; j++) {
        int j1 = (j + 1) % sl;
        uint32_t col = (j & 1) ? a : b;
        gb_tri(top, ring0 + j, ring0 + j1, col, c);
        for (int i = 0; i + 2 < st; i++)
            gb_quad(ring0 + i * sl + j, ring0 + i * sl + j1, ring0 + (i + 1) * sl + j1, ring0 + (i + 1) * sl + j, col, c);
        gb_tri(bot, ring0 + (st - 2) * sl + j, ring0 + (st - 2) * sl + j1, col, c);
    }
}

/* ── Added for the Neon tunnel (youkorr) ─────────────────────────────────── */

/* Catmull-Rom between stations: sub points per span, so a hull given by a few
 * stations comes out as a smooth curve along its length, not a chain of cones */
static int gb_smooth(const float *in, int n, int sub, float *out)
{
    int k = 0;
    for (int i = 0; i + 1 < n; i++)
        for (int s = 0; s < sub; s++) {
            float t = (float)s / (float)sub;
            float p0 = in[i > 0 ? i - 1 : 0], p1 = in[i], p2 = in[i + 1], p3 = in[i + 2 < n ? i + 2 : n - 1];
            float t2 = t * t, t3 = t2 * t;
            out[k++] = 0.5f * (2.f * p1 + (-p0 + p2) * t + (2.f * p0 - 5.f * p1 + 4.f * p2 - p3) * t2 +
                               (-p0 + 3.f * p1 - 3.f * p2 + p3) * t3);
        }
    out[k++] = in[n - 1];
    return k;
}

/* A hull along x through stations (x, centre y, half height, half width), smoothed
 * sub times between them, k sides, cross-sections a superellipse of exponent e
 * (2: an ellipse; more: squarer, as a real fuselage). The top in top, the bottom in
 * bot, and a stripe of colour stripe along the spine (0: none). */
static void gb_hull(const float (*st)[4], int n, int sub, int k, float e, uint32_t top, uint32_t bot,
                    uint32_t stripe, uint32_t cap0, uint32_t cap1)
{
    float in[4][16], out[4][GB_RMAX_S];
    for (int c = 0; c < 4; c++)
        for (int i = 0; i < n; i++)
            in[c][i] = st[i][c];
    int ns = 0;
    for (int c = 0; c < 4; c++)
        ns = gb_smooth(in[c], n, sub, out[c]);
    static float sec[GB_RMAX_S * GB_RMAX_K][2];
    static uint32_t rgb[GB_RMAX_S * GB_RMAX_K];
    for (int s = 0; s < ns; s++)
        for (int j = 0; j < k; j++) {
            float a = GB_PI2 * (float)j / (float)k, ca = cosf(a), sa = sinf(a);
            float cz = copysignf(powf(fabsf(ca), 2.f / e), ca), sy = copysignf(powf(fabsf(sa), 2.f / e), sa);
            sec[s * k + j][0] = out[3][s] * cz;
            sec[s * k + j][1] = out[1][s] + out[2][s] * sy;
        }
    for (int s = 0; s + 1 < ns; s++)
        for (int j = 0; j < k; j++) {
            float mid = GB_PI2 * ((float)j + 0.5f) / (float)k;
            bool spine = stripe && fabsf(mid - GB_PI * 0.5f) < GB_PI2 / (float)k;
            rgb[s * k + j] = spine ? stripe : sinf(mid) >= -0.2f ? top : bot;
        }
    gb_loft(out[0], ns, sec, k, rgb, cap0, cap1);
}

/* A wing or a fin: a flat four-cornered panel given in the plane of (u, v) by its
 * root (front, back) and its tip (front, back), with thickness th at the root and
 * a third of it at the tip, its leading edge rounded. axis 1: a wing (span along z,
 * thickness in y); axis 2: a fin (span along y, thickness in z). */
static void gb_wing(float root_front, float root_back, float tip_front, float tip_back, float span0, float span1,
                    float base, float th, int axis, uint32_t top, uint32_t bot, uint32_t edge)
{
    /* chordwise: leading edge, quarter, trailing edge; top and bottom */
    const float frac[4] = { 0.f, 0.08f, 0.35f, 1.f }, thick[4] = { 0.25f, 0.8f, 1.f, 0.15f };
    int v[2][4][2];
    for (int s = 0; s < 2; s++) {
        float f = s ? tip_front : root_front, b = s ? tip_back : root_back, t = s ? th * 0.35f : th;
        float sp = s ? span1 : span0;
        for (int i = 0; i < 4; i++)
            for (int u = 0; u < 2; u++) {
                float x = f + (b - f) * frac[i], h = (u ? 0.5f : -0.5f) * t * thick[i];
                v[s][i][u] = axis == 1 ? gb_v(x, base + h, sp) : gb_v(x, sp, base + h);
            }
    }
    float c[3] = { (root_front + root_back + tip_front + tip_back) * 0.25f, 0, 0 };
    if (axis == 1) { c[1] = base; c[2] = (span0 + span1) * 0.5f; } else { c[1] = (span0 + span1) * 0.5f; c[2] = base; }
    for (int i = 0; i + 1 < 4; i++)
        for (int u = 0; u < 2; u++)
            gb_quad(v[0][i][u], v[0][i + 1][u], v[1][i + 1][u], v[1][i][u], i == 0 ? edge : u ? top : bot, c);
    for (int s = 0; s < 2; s++)   /* root and tip: closed */
        for (int i = 0; i + 1 < 4; i++)
            gb_quad(v[s][i][0], v[s][i + 1][0], v[s][i + 1][1], v[s][i][1], s ? edge : bot, c);
    gb_quad(v[0][3][0], v[1][3][0], v[1][3][1], v[0][3][1], bot, c);   /* trailing edge */
}
