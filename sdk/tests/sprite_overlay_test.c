/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * examples/sprite_bench/sprite_overlay.h on a computer, over examples/hello's 3D:
 * the four modes come in turn, 300 frames each; sprites queued to the renderer
 * ("tile") give exactly the picture the CPU gives drawing them after e3d_end, with
 * one thread and with two, with the 3D target inside a larger frame (every mode
 * clips to the 3D target); with no PPA
 * the PPA mode draws that same picture and counts itself as fallback; nothing is
 * written outside the frame. */
#define SPR_OVERLAY_HOST
#include "../examples/hello/hello.h"
#include "../examples/sprite_bench/sprite_overlay.h"

#include <stdlib.h>

enum { FW = HELLO_W + 40, FH = HELLO_H, S = FW + 8, X0 = 24 };

static int fails;
#define FAIL(...) do { printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); fails++; } while (0)

/* frame f of hello, with the overlay in whatever mode it is in; the 3D at X0 in a wider frame */
static void frame(hello_scene *h, spr_overlay *o, uint16_t *fb, unsigned f)
{
    for (int i = 0; i < S * FH; i++) fb[i] = 0x1234;
    /* hello_draw, opened up so the overlay can queue before e3d_end */
    e3d_t *e = h->e;
    e3d_begin(e, fb + X0, S);
    e3d_object ob;
    e3d_object_init(&ob, h->floor);
    e3d_draw(e, &ob);
    for (int i = 0; i < 3; i++) {
        float a = (float)f * 0.03f + (float)i * 2.094f;
        e3d_object_init(&ob, h->ball);
        e3d_move(&ob.m, 520.f + 220.f * cosf(a), 70.f + 40.f * fabsf(sinf(a * 2.f)), 220.f * sinf(a));
        e3d_draw(e, &ob);
    }
    spr_overlay_queue(o, e, HELLO_W, HELLO_H);
    e3d_end(e);
    spr_overlay_draw(o, fb, S, FW, FH, X0, 0, NULL);
}

int main(void)
{
    static spr_overlay o;
    static uint16_t fb[S * FH], cpu[S * FH], pic[S * FH];
    hello_scene *h1 = hello_create(1), *h2 = hello_create(2);
    if (!spr_overlay_init(&o) || !h1 || !h2) { printf("FAIL: setup\n"); return 1; }
    for (unsigned f = 0; f < 1200; f++) {
        frame(h1, &o, fb, f);
        spr_overlay_frame(&o, 1000);
        if (o.mode != (int)(f / 300)) { FAIL("frame %u in mode %d", f, o.mode); break; }
        for (int y = 0; y < FH; y++)
            for (int x = FW; x < S; x++)
                if (fb[y * S + x] != 0x1234) { FAIL("frame %u drew outside", f); y = FH; break; }
    }
    /* each mode against the CPU drawing the same layout over the same 3D: the 3D alone
     * (frame 42 is in the "none" phase), then the layout drawn by the CPU */
    for (int m = SPR_CPU; m <= SPR_TILE; m++)
        for (int t = 1; t <= 2; t++) {
            hello_scene *hh = t == 1 ? h1 : h2;
            o.frame = (unsigned)(m * 300 + 42);
            frame(hh, &o, fb, 7);
            if (o.mode != m) FAIL("mode %d expected, %d", m, o.mode);
            spr_place layout[18];
            int n = o.n;
            memcpy(layout, o.p, sizeof layout);
            o.frame = 42;
            frame(hh, &o, cpu, 7);
            spr_draw_cpu(cpu + X0, S, HELLO_W, HELLO_H, &o, layout, 0, n);   /* clipped to the 3D target */
            int d = 0, drawn = 0;
            for (int i = 0; i < S * FH; i++) d += fb[i] != cpu[i];
            o.frame = 42;
            frame(hh, &o, pic, 7);
            for (int i = 0; i < S * FH; i++) drawn += pic[i] != cpu[i];
            if (d) FAIL("%s mode with %d thread(s) differs from the CPU in %d pixels", spr_mode_name[m], t, d);
            if (drawn < 2000) FAIL("%s mode: only %d sprite pixels", spr_mode_name[m], drawn);
        }
    if (o.ppa_fallback_frames < 300) FAIL("fallback frames %lu", (unsigned long)o.ppa_fallback_frames);
    if (o.queue_refused) FAIL("queue refused %lu", (unsigned long)o.queue_refused);
    spr_overlay_report(&o, stdout);
    spr_overlay_free(&o);
    hello_free(h1);
    hello_free(h2);
    printf(fails ? "%d failure(s)\n" : "sprite_overlay: all good\n", fails);
    return fails != 0;
}
