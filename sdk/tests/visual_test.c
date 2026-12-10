/* Dithering and edge smoothing: what they promise, checked on the shipped code. */
#include "../e3d/src/e3d_render.c"
#include <stdio.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)

static uint32_t rng = 12345;
static uint16_t rnd16(void) { rng = rng * 1103515245u + 12345u; return (uint16_t)(rng >> 16); }

/* a picture with hard diagonal edges, a flat area and noise, as a scene has */
static void scene(uint16_t *p, int w, int h, int stride)
{
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            uint16_t c = (x * 3 + y * 2) % 97 < 48 ? 0xF800 : 0x001F;
            if (x > w / 2 && y > h / 2) c = 0x7BEF;
            if ((x ^ y) % 29 == 0) c = rnd16();
            p[(size_t)y * stride + x] = c;
        }
}

/* the renderer's order: every band through its tile, then the seams */
static void band(e3d_t *e, int b)
{
    tile_t *tl = &e->tile[0];
    int y0 = b * TILE_H, y1 = y0 + TILE_H > e->h ? e->h : y0 + TILE_H;
    tl->y0 = y0;
    tl->y1 = y1;
    for (int y = y0; y < y1; y++) memcpy(tl->c + (y - y0) * e->w, e->fb + (size_t)y * e->stride, (size_t)e->w * 2);
    aa_tile(e, tl);
    for (int y = y0; y < y1; y++) memcpy(e->fb + (size_t)y * e->stride, tl->c + (y - y0) * e->w, (size_t)e->w * 2);
}
static void smooth(e3d_t *e)
{
    for (int b = 0; b < e->nbands; b++) band(e, b);
    aa_seams(e);
}
static void smooth_reversed(e3d_t *e)
{
    for (int b = e->nbands - 1; b >= 0; b--) band(e, b);
    aa_seams(e);
}

int main(void)
{
    enum { W = 64, H = 48, S = W + 5 };
    /* 1. dither: every shade between two RGB565 steps comes out as a mix of exactly those two,
     *    in the right proportion, and full white stays white */
    for (int v = 0; v < 255 * 4; v++) {
        int32_t c = (v << 16) / 4;   /* quarter steps of 8-bit */
        int lo = 0, hi = 0, n = 0;
        for (int t = 0; t < 16; t++) {
            uint16_t p = pack565_d(c, 0, 0, t);
            int r = p >> 11;
            if (r == (c >> 19)) lo++;
            else if (r == (c >> 19) + 1) hi++;
            n++;
        }
        CHECK(lo + hi == n);
        double want = ((double)c / 65536.0 - (double)((c >> 19) << 3)) / 8.0;   /* share of the upper step */
        if ((c >> 19) < 31)   /* the top step has no step above it: it stays white */
            CHECK(hi / 16.0 > want - 0.07 && hi / 16.0 < want + 0.07);
    }
    CHECK(pack565_d(C_MAX, C_MAX, C_MAX, 15) == 0xFFFF);
    CHECK(pack565_d(0, 0, 0, 0) == 0);

    /* 1b. the shortcut for spans with room is the clamped path, exactly */
    for (int32_t c = 0; c <= C_MAX - (8 << 16); c += 4099)
        for (int t = 0; t < 16; t++)
            CHECK(pack565_dn(c, c / 2, C_MAX - (8 << 16) - c, t) == pack565_d(c, c / 2, C_MAX - (8 << 16) - c, t));
    CHECK(span_room(0, 0, 10) && !span_room(C_MAX, 0, 1) && !span_room(0, (C_MAX - (6 << 16)) / 9, 10));

    /* 2. edge smoothing, done as the renderer does it: each band in its tile, then the seams */
    e3d_t *e = e3d_create(W, H, 1);
    CHECK(e);
    uint16_t *fb = calloc((size_t)S * H, 2);
    CHECK(fb);
    e->fb = fb;
    e->stride = S;
    for (int i = 0; i < S * H; i++) fb[i] = 0x4208;
    smooth(e);
    for (int i = 0; i < S * H; i++) CHECK(fb[i] == 0x4208);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) fb[y * S + x] = x < W / 2 ? 0xFFFF : 0x0000;
    smooth(e);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) CHECK(fb[y * S + x] == (x < W / 2 ? 0xFFFF : 0x0000));

    /* 3. a staircase is softened, only next to it, and on the band seams as well */
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) fb[y * S + x] = x < y ? 0xFFFF : 0x0000;
    smooth(e);
    int soft = 0, far = 0, seam = 0;
    for (int y = 1; y < H - 1; y++)
        for (int x = 1; x < W - 1; x++) {
            uint16_t c = fb[y * S + x];
            if (c != 0xFFFF && c != 0x0000) {
                soft++;
                if (x < y - 2 || x > y + 1) far++;
                if (y % TILE_H == 0 || y % TILE_H == TILE_H - 1) seam++;
            }
        }
    CHECK(soft > H / 2);
    CHECK(far == 0);
    CHECK(seam >= 2 * (H / TILE_H) - 2);   /* both rows of every seam crossed by the stair */
    for (int y = 0; y < H; y++)
        for (int x = W; x < S; x++) CHECK(fb[y * S + x] == (x < y ? 0xFFFF : 0x0000));

    /* 4. the bands are independent: drawn in any order, the same picture */
    uint16_t *one = calloc((size_t)S * H, 2), *two = calloc((size_t)S * H, 2);
    CHECK(one && two);
    scene(fb, W, H, S);
    memcpy(one, fb, (size_t)S * H * 2);
    memcpy(two, fb, (size_t)S * H * 2);
    e->fb = one;
    smooth(e);
    e->fb = two;
    smooth_reversed(e);
    CHECK(memcmp(one, two, (size_t)S * H * 2) == 0);
    e->fb = NULL;
    printf("Dither proportions, white and black, flat and straight edges untouched, staircase softened, "
           "padding untouched, bands in any order give one picture, the dither shortcut is the clamped path: OK\n");
    free(fb); free(one); free(two);
    e3d_destroy(e);
    return 0;
}
