/* SPDX-License-Identifier: MIT
 * sprite_rgba_render FILE.rgba W H FORMAT BG: makes a sprite with
 * e3d_sprite_from_rgba from raw RGBA (W*H*4 bytes), draws it at (0, 0) on a
 * W x H frame filled with BG (RGB565, hex), writes the frame to stdout as
 * little-endian RGB565 and the format chosen to stderr. For sprite_tool_test.py. */
#include "e3d_sprite.h"

#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 6)
        return 2;
    int w = atoi(argv[2]), h = atoi(argv[3]), fmt = atoi(argv[4]);
    uint8_t *rgba = malloc((size_t)w * h * 4);
    FILE *f = fopen(argv[1], "rb");
    if (!rgba || !f || fread(rgba, 4, (size_t)w * h, f) != (size_t)w * h)
        return 3;
    fclose(f);
    e3d_sprite s;
    if (!e3d_sprite_from_rgba(&s, rgba, w, h, 0, fmt))
        return 4;
    free(rgba);   /* the sprite keeps nothing of it */
    uint16_t bg = (uint16_t)strtol(argv[5], NULL, 16);
    uint16_t *fb = malloc(sizeof(uint16_t) * (size_t)w * h);
    for (int i = 0; i < w * h; i++)
        fb[i] = bg;
    e3d_sprite_draw(fb, w, w, h, 0, 0, &s);
    for (int i = 0; i < w * h; i++) {
        putchar(fb[i] & 255);
        putchar(fb[i] >> 8);
    }
    fprintf(stderr, "%d\n", s.format);
    e3d_sprite_free(&s);
    free(fb);
    return 0;
}
