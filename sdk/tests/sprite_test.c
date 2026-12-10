/* SPDX-License-Identifier: MIT
 * Sprites (e3d_sprite.h) on blobs built byte by byte here, so the layout is
 * checked against its own description and not against the tool that writes it. */
#include "e3d_sprite.h"

#include <stdio.h>
#include <string.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint8_t blob[4096] __attribute__((aligned(4)));

static size_t head(int fmt, int flags, int w, int h, int key, int fg, int bg, int nc)
{
    memset(blob, 0, sizeof blob);
    memcpy(blob, "E3DS", 4);
    blob[4] = 1; blob[5] = (uint8_t)fmt; blob[6] = (uint8_t)flags;
    int v[6] = { w, h, key, fg, bg, nc };
    for (int i = 0; i < 6; i++) { blob[8 + 2 * i] = (uint8_t)v[i]; blob[9 + 2 * i] = (uint8_t)(v[i] >> 8); }
    return E3D_SPRITE_HEADER;
}

static void put16(size_t at, uint16_t v) { blob[at] = (uint8_t)v; blob[at + 1] = (uint8_t)(v >> 8); }

#define FW 12
#define FH 8
static uint16_t fb[FH * 16];   /* stride 16: the padding must never be written */

static void clear(void) { for (int i = 0; i < FH * 16; i++) fb[i] = 0x1111; }
static uint16_t at(int x, int y) { return fb[y * 16 + x]; }
static int padding_intact(void)
{
    for (int y = 0; y < FH; y++)
        for (int x = FW; x < 16; x++)
            if (fb[y * 16 + x] != 0x1111) return 0;
    return 1;
}

int main(void)
{
    e3d_sprite s;

    /* MONO 10x2: row 0 = 1010000011, row 1 all 0; fg 0xFFFF, bg 0x0000 */
    size_t n = head(E3D_SPRITE_MONO, 0, 10, 2, 0, 0xFFFF, 0x0000, 0);
    blob[n] = 0xA0; blob[n + 1] = 0xC0;   /* 10100000 11...... */
    n += 4;
    CHECK(e3d_sprite_from_blob(&s, blob, n), "mono loads");
    CHECK(!e3d_sprite_from_blob(&s, blob, n - 1), "mono one byte short is refused");
    clear();
    e3d_sprite_draw(fb, 16, FW, FH, 1, 1, &s);
    CHECK(at(1, 1) == 0xFFFF && at(2, 1) == 0x0000 && at(3, 1) == 0xFFFF && at(9, 1) == 0xFFFF && at(10, 1) == 0xFFFF,
          "mono bits, first pixel in the top bit");
    CHECK(at(1, 2) == 0x0000 && at(0, 1) == 0x1111 && at(11, 1) == 0x1111, "mono 0 bits drawn in bg, nothing outside");
    blob[6] = E3D_SPRITE_KEY;
    e3d_sprite_from_blob(&s, blob, n);
    clear();
    e3d_sprite_draw_tinted(fb, 16, FW, FH, 1, 1, &s, 0xF800);
    CHECK(at(1, 1) == 0xF800 && at(2, 1) == 0x1111 && at(1, 2) == 0x1111, "keyed mono: 0 bits transparent, tinted");

    /* PAL8 3x2, palette of 3, index 2 transparent */
    n = head(E3D_SPRITE_PAL8, E3D_SPRITE_KEY, 3, 2, 2, 0, 0, 3);
    put16(n, 0xF800); put16(n + 2, 0x07E0); put16(n + 4, 0x0000); n += 6;
    const uint8_t idx[6] = { 0, 1, 2, 1, 0, 2 };
    memcpy(blob + n, idx, 6); n += 6;
    CHECK(e3d_sprite_from_blob(&s, blob, n), "pal8 loads");
    clear();
    e3d_sprite_draw(fb, 16, FW, FH, 0, 0, &s);
    CHECK(at(0, 0) == 0xF800 && at(1, 0) == 0x07E0 && at(2, 0) == 0x1111 && at(0, 1) == 0x07E0 && at(2, 1) == 0x1111,
          "pal8 colours and its transparent index");
    blob[18] = 0; blob[19] = 0;
    CHECK(!e3d_sprite_from_blob(&s, blob, n), "pal8 with no colours refused");
    blob[18] = 1; blob[19] = 1;   /* 257 */
    CHECK(!e3d_sprite_from_blob(&s, blob, n), "pal8 with 257 colours refused");

    /* RGB565 4x3 keyed on 0xF81F, drawn half off the top-left and the right */
    n = head(E3D_SPRITE_RGB565, E3D_SPRITE_KEY, 4, 3, 0xF81F, 0, 0, 0);
    for (int i = 0; i < 12; i++) put16(n + 2 * i, (uint16_t)(i == 5 ? 0xF81F : 0x0100 + i));
    n += 24;
    CHECK(e3d_sprite_from_blob(&s, blob, n), "rgb565 loads");
    clear();
    e3d_sprite_draw(fb, 16, FW, FH, -1, -1, &s);
    CHECK(at(0, 0) == 0x1111 && at(1, 0) == 0x0106 && at(2, 0) == 0x0107 && at(0, 1) == 0x0109,
          "rgb565 clipped at the top left, key skipped");
    clear();
    e3d_sprite_draw(fb, 16, FW, FH, FW - 2, FH - 1, &s);
    CHECK(at(FW - 2, FH - 1) == 0x0100 && at(FW - 1, FH - 1) == 0x0101 && padding_intact(), "clipped at the right and bottom");
    clear();
    e3d_sprite_draw(fb, 16, FW, FH, -10, 3, &s);
    e3d_sprite_draw(fb, 16, FW, FH, 3, 100, &s);
    int untouched = 1;
    for (int i = 0; i < FH * 16; i++) untouched &= fb[i] == 0x1111;
    CHECK(untouched, "wholly outside draws nothing");
    clear();
    e3d_sprite_draw_part(fb, 16, FW, FH, 5, 5, &s, 2, 1, 2, 2);
    CHECK(at(5, 5) == 0x0106 && at(6, 5) == 0x0107 && at(5, 6) == 0x010A && at(6, 6) == 0x010B && at(7, 5) == 0x1111,
          "one frame of a sheet");

    /* RGB565A8 3x1: alpha 255, 0, 128 over 0x1111 */
    n = head(E3D_SPRITE_RGB565A8, 0, 3, 1, 0, 0, 0, 0);
    put16(n, 0xFFFF); put16(n + 2, 0xFFFF); put16(n + 4, 0xFFFF);
    blob[n + 6] = 255; blob[n + 7] = 0; blob[n + 8] = 128;
    n += 9;
    CHECK(e3d_sprite_from_blob(&s, blob, n), "rgba loads");
    clear();
    e3d_sprite_draw(fb, 16, FW, FH, 0, 0, &s);
    uint16_t mid = at(2, 0);
    int r = mid >> 11, g = (mid >> 5) & 63, b = mid & 31;
    /* 0x1111 is r 2, g 8, b 17; halfway to white is about r 16, g 35, b 24 */
    CHECK(at(0, 0) == 0xFFFF && at(1, 0) == 0x1111, "alpha 255 copies, 0 leaves");
    CHECK(r >= 15 && r <= 17 && g >= 34 && g <= 37 && b >= 23 && b <= 25, "alpha 128 blends halfway (%d %d %d)", r, g, b);

    /* refusals */
    blob[0] = 'X';
    CHECK(!e3d_sprite_from_blob(&s, blob, n), "bad magic refused");
    blob[0] = 'E'; blob[4] = 2;
    CHECK(!e3d_sprite_from_blob(&s, blob, n), "unknown version refused");
    blob[4] = 1; blob[5] = 9;
    CHECK(!e3d_sprite_from_blob(&s, blob, n), "unknown format refused");
    blob[5] = E3D_SPRITE_RGB565A8;
    CHECK(!e3d_sprite_from_blob(&s, blob + 1, n - 1), "odd address refused");

    printf("%s\n", fails ? "sprite test FAILED" : "sprite test ok");
    return fails != 0;
}
