/* Dithering: what it promises, checked on the shipped code, and that it is off
 * unless a game asks for it. */
#include "../e3d/src/e3d_render.c"
#include <stdio.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)

int main(void)
{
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

    /* 2. off by default: a game that never mentions it looks as it always did */
    e3d_t *e = e3d_create(64, 48, 1);
    CHECK(e && !e3d_params_get(e)->dither);
    e3d_destroy(e);
    printf("Dither proportions, white and black, the dither shortcut is the clamped path, off by default: OK\n");
    return 0;
}
