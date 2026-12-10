/* SPDX-License-Identifier: MIT
 * sprite_render FILE.e3ds W H X Y BG: draws the sprite with e3d_sprite_draw onto a
 * W x H frame filled with BG (RGB565, hex) at (X, Y), and writes the frame to
 * stdout as little-endian RGB565. For tests/sprite_tool_test.py. */
#include "e3d_sprite.h"

#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 7)
        return 2;
    static uint8_t blob[1 << 20] __attribute__((aligned(4)));
    FILE *f = fopen(argv[1], "rb");
    if (!f)
        return 3;
    size_t n = fread(blob, 1, sizeof blob, f);
    fclose(f);
    e3d_sprite s;
    if (!e3d_sprite_from_blob(&s, blob, n))
        return 4;
    int w = atoi(argv[2]), h = atoi(argv[3]), x = atoi(argv[4]), y = atoi(argv[5]);
    uint16_t bg = (uint16_t)strtol(argv[6], NULL, 16);
    uint16_t *fb = malloc(sizeof(uint16_t) * (size_t)w * h);
    for (int i = 0; i < w * h; i++)
        fb[i] = bg;
    e3d_sprite_draw(fb, w, w, h, x, y, &s);
    for (int i = 0; i < w * h; i++) {
        putchar(fb[i] & 255);
        putchar(fb[i] >> 8);
    }
    free(fb);
    return 0;
}
