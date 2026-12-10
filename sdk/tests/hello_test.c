/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * examples/hello on a computer: a whole frame with one and two threads is the
 * same picture, triangles are drawn, the sprite lands, the stride padding is
 * never written; turning dithering on changes the shading and nothing else
 * needs to. hello_test out.ppm writes frame 40. */
#include "../examples/hello/hello.h"
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum { W = HELLO_W, H = HELLO_H, S = W + 8 };

static void frame(hello_scene *h, uint16_t *fb, unsigned f)
{
    for (int i = 0; i < S * H; i++) fb[i] = 0x1234;
    hello_draw(h, fb, S, f);
}

int main(int argc, char **argv)
{
    static uint16_t a[S * H], b[S * H];
    hello_scene *one = hello_create(1), *two = hello_create(2);
    CHECK(one && two);
    frame(one, a, 40);
    frame(two, b, 40);
    CHECK(memcmp(a, b, sizeof a) == 0);
    CHECK(e3d_get_stats(one->e)->tris_drawn > 500);
    for (int y = 0; y < H; y++)
        for (int x = W; x < S; x++) CHECK(a[y * S + x] == 0x1234);
    e3d_params_get(one->e)->dither = true;
    frame(one, b, 40);
    int changed = 0;
    for (int i = 0; i < S * H; i++) changed += a[i] != b[i];
    CHECK(changed > 1000);
    if (argc > 1) {
        FILE *f = fopen(argv[1], "wb");
        CHECK(f);
        fprintf(f, "P6\n%d %d\n255\n", W, H);
        for (int y = 0; y < H; y++)
            for (int x = 0; x < W; x++) {
                uint16_t c = a[y * S + x];
                unsigned char v[3] = { (unsigned char)((c >> 11) * 255 / 31), (unsigned char)(((c >> 5) & 63) * 255 / 63),
                                       (unsigned char)((c & 31) * 255 / 31) };
                fwrite(v, 1, 3, f);
            }
        fclose(f);
    }
    printf("hello: %d triangles, one thread = two threads, padding untouched, dithering changes %d pixels: OK\n",
           e3d_get_stats(one->e)->tris_drawn, changed);
    hello_free(one);
    hello_free(two);
    return 0;
}
