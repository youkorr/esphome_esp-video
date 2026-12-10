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

    /* 2. edge smoothing: a flat picture is left alone, a straight vertical edge too */
    e3d_t *e = e3d_create(W, H, 1);
    CHECK(e);
    uint16_t *fb = calloc((size_t)S * H, 2), *one = calloc((size_t)S * H, 2), *two = calloc((size_t)S * H, 2);
    CHECK(fb && one && two);
    e->fb = fb;
    e->stride = S;
    for (int i = 0; i < S * H; i++) fb[i] = 0x4208;
    aa_frame(e);
    for (int i = 0; i < S * H; i++) CHECK(fb[i] == 0x4208);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) fb[y * S + x] = x < W / 2 ? 0xFFFF : 0x0000;
    aa_frame(e);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) CHECK(fb[y * S + x] == (x < W / 2 ? 0xFFFF : 0x0000));

    /* 3. a staircase is softened, and only next to it */
    for (int y = 0; y < H; y++)
        for (int x = 0; x < S; x++) fb[y * S + x] = x < y ? 0xFFFF : 0x0000;
    aa_frame(e);
    int soft = 0, far = 0;
    for (int y = 1; y < H - 1; y++)
        for (int x = 1; x < W - 1; x++) {
            uint16_t c = fb[y * S + x];
            if (c != 0xFFFF && c != 0x0000) {
                soft++;
                if (x < y - 2 || x > y + 1) far++;
            }
        }
    CHECK(soft > H / 2);
    CHECK(far == 0);
    /* nothing outside the picture's width (the padding of the stride) is touched */
    for (int y = 0; y < H; y++)
        for (int x = W; x < S; x++) CHECK(fb[y * S + x] == (x < y ? 0xFFFF : 0x0000));

    /* 4. split over two threads: either half first gives the one-thread result */
    scene(fb, W, H, S);
    memcpy(one, fb, (size_t)S * H * 2);
    memcpy(two, fb, (size_t)S * H * 2);
    e->fb = one;
    aa_frame(e);                                   /* one thread */
    CHECK(tile_alloc(&e->tile[1], W));
    e->threads = 2;
    for (int order = 0; order < 2; order++) {
        memcpy(two, fb, (size_t)S * H * 2);
        e->fb = two;
        aa_part(e, order);
        aa_part(e, !order);
        int mid = H / 2;
        memcpy(two + (size_t)(mid - 1) * S, e->tile[0].c + 3 * W, W * 2);
        memcpy(two + (size_t)mid * S, e->tile[1].c + 3 * W, W * 2);
        CHECK(memcmp(one, two, (size_t)S * H * 2) == 0);
    }
    e->threads = 1;
    e->fb = NULL;
    printf("Dither proportions, white and black, flat and straight edges untouched, staircase softened, "
           "padding untouched, two-thread split identical to one thread in both orders: OK\n");
    free(fb); free(one); free(two);
    e3d_destroy(e);
    return 0;
}
