/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * examples/sprite_bench/sprite_overlay.h on a computer: the three modes come in
 * turn, 300 frames each; with no PPA the PPA mode draws the very picture the CPU
 * mode does and counts itself as fallback; no sprite leaves the frame. */
#define SPR_OVERLAY_HOST
#include "../examples/sprite_bench/sprite_overlay.h"

#include <stdlib.h>

enum { W = 400, H = 240, S = W + 8 };

int main(void)
{
    static spr_overlay o;
    static uint16_t fb[S * H], cpu[S * H];
    int fails = 0;
    if (!spr_overlay_init(&o)) { printf("FAIL: assets\n"); return 1; }
    for (unsigned f = 0; f < 900; f++) {
        for (int i = 0; i < S * H; i++) fb[i] = 0x1234;
        spr_overlay_draw(&o, fb, S, W, H, NULL);
        spr_overlay_frame(&o, 1000);
        int want = (int)(f / 300);
        if (o.mode != want) { printf("FAIL: frame %u in mode %d\n", f, o.mode); fails++; break; }
        for (int y = 0; y < H; y++)
            for (int x = W; x < S; x++)
                if (fb[y * S + x] != 0x1234) { printf("FAIL: frame %u drew outside\n", f); fails++; y = H; break; }
        if (f % 300 == 7) {                   /* the same layout in each mode: frames 7, 307, 607 */
            int changed = 0;
            for (int i = 0; i < S * H; i++) changed += fb[i] != 0x1234;
            if (want == SPR_NONE && changed) { printf("FAIL: sprites with none\n"); fails++; }
            if (want != SPR_NONE && changed < 2000) { printf("FAIL: %d pixels in mode %d\n", changed, want); fails++; }
        }
    }
    /* the PPA mode with no PPA gives the CPU's picture of the same frame */
    for (int i = 0; i < S * H; i++) fb[i] = 0;
    o.frame = 600 + 42;
    spr_overlay_draw(&o, fb, S, W, H, NULL);
    spr_place p[18];
    int n = spr_layout(p, W, H, 642);
    for (int i = 0; i < S * H; i++) cpu[i] = 0;
    spr_draw_cpu(cpu, S, W, H, &o, p, 0, n);
    if (memcmp(fb, cpu, sizeof fb)) { printf("FAIL: the fallback differs from the CPU\n"); fails++; }
    if (o.frames[0] != 300 || o.frames[1] != 300 || o.frames[2] != 300 || o.ppa_fallback_frames < 300) {
        printf("FAIL: counts %llu %llu %llu fallback %lu\n", (unsigned long long)o.frames[0],
               (unsigned long long)o.frames[1], (unsigned long long)o.frames[2], (unsigned long)o.ppa_fallback_frames);
        fails++;
    }
    spr_overlay_report(&o, stdout);
    spr_overlay_free(&o);
    printf(fails ? "%d failure(s)\n" : "sprite_overlay: all good\n", fails);
    return fails != 0;
}
