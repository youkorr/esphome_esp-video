# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of the ESP32-P4 3D SDK K60E preview (developed in youkorr/esphome_esp-video, e3d_quality/)
"""The automatic Space Karting benchmark, unchanged: replace(), region(), prepare()
and benchmark() are copied from tools/prepare_karting_sdk.py of
youkorr/ESP32_P4_Launcher, branch sdk/esp32p4-3d-v0.3-preview (b165052), so
the CSV and status files have the same columns as the SDK 0.3 runs.

prepare() takes the game off Gil's presenter thread onto two compositor
surfaces and keeps one-second aggregates; benchmark() fixes the seed, drives
the race automatically for 2400 rendered frames and writes
/sd/<name>.csv and /sd/<name>_status.txt.

Only ROOT differs: it is the SDK copy beside this file.
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "sdk"


def replace(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"Unexpected source anchor: {old[:120]}")
    return s.replace(old, new, 1)


def region(s, start, end, new):
    a = s.index(start)
    b = s.index(end, a)
    return s[:a] + new + s[b:]



def prepare(game):
    path = game / "main.c"
    s = path.read_text(encoding="utf-8")
    shutil.copyfile(ROOT / "examples/neon_r13/p4g_fps_hud.h", game / "p4g_fps_hud.h")
    for name in ("p4g_target.h", "p4g_papp.h"):
        shutil.copyfile(ROOT / "include" / name, game / name)
    s = replace(s, "#include <sys/stat.h>", '#include <sys/stat.h>\n#include "p4g_fps_hud.h"\n#include "p4g_papp.h"')
    s = replace(s, "static bool g_invert, g_show_fps;", "static bool g_invert, g_show_fps = true;")
    # New saved key: older fps=0 settings no longer hide the new HUD by default.
    s = replace(s, r"fps=%d\n", r"fpshud=%d\n")
    s = replace(s, '!strcmp(key, "fps")', '!strcmp(key, "fpshud")')
    s = s.replace("g_hud.show_fps = g_show_fps;", "g_hud.show_fps = false;")
    s = replace(s, '.id = "giltal.spacekarting", .name = "Space Karting"', '.id = "youkorr.spacekarting_r5", .name = "Space Karting R5"')
    s = replace(s, '#define DATA_DIR "/sd/data/spacekarting"', '#define DATA_DIR "/sd/data/spacekarting_r5"')
    # No app-owned framebuffers or presenter thread. The two compositor
    # surfaces already provide ownership transfer and async presentation.
    s = region(s, "static papp_sem_t *g_pres_go, *g_pres_done;", "static void gm_click", """static const uint16_t *g_last_frame;

""")
    # Menu draws multiple presents; snapshot once before either surface is
    # reused. Snapshot is never modified while gm_menu reads it. It is not
    # DMA input, so normal PSRAM is sufficient. No snapshot in race loop.
    s = replace(s, """    papp_sem_take(g_pres_done, PAPP_WAIT_FOREVER);
    audio_engine(0, 0, 0);
    gm_ctx_t c = { g_surf, W, H, g_pres_buf, gm_click };
    int r = gm_menu(&c, title, rows, n, 0);
    papp_sem_give(g_pres_done);""", """    audio_engine(0, 0, 0);
    uint16_t *bg = g_last_frame ? papp_alloc(sizeof(uint16_t) * W * H, PAPP_MEM_LARGE, 64) : NULL;
    if (bg) memcpy(bg, g_last_frame, sizeof(uint16_t) * W * H);
    g_last_frame = NULL;
    gm_ctx_t c = { g_surf, W, H, bg, gm_click };
    int r = gm_menu(&c, title, rows, n, 0);
    if (bg) papp_free(bg);""")
    s = replace(s, "static papp_surface_t *g_surf;", "static papp_surface_t *g_surf;\nstatic p4g_papp g_present;")
    s = region(s, "    papp_surface_cfg_t cfg = { .width = W,", "    uint16_t *fb[2];", """    if (p4g_papp_open(&g_present, W, H, PAPP_SCALE_FIT_ASPECT))
        g_surf = g_present.surface;
""")
    s = region(s, "    uint16_t *fb[2];", "    e3d_t *e = e3d_create", "")
    s = replace(s, "    bool ok = pres && e;", "    bool ok = g_surf && e;")
    s = replace(s, """        if (pres) {
            g_pres_buf = NULL;
            papp_sem_give(g_pres_go);
            papp_thread_join(pres, PAPP_WAIT_FOREVER, NULL);
        }
""", "")
    s = replace(s, """        if (e)
            e3d_destroy(e);
        return 1;""", """        if (e)
            e3d_destroy(e);
        p4g_papp_close(&g_present);
        return 1;""")
    s = replace(s, "    int cur = 0, frames = 0;", """    int frames = 0;
    uint32_t direct_frames = 0, direct_errors = 0, hud_frames = 0;
    unsigned hud_fps = 0;
    bool hud_valid = false;
    int64_t hud_start = 0;
    int64_t direct_present_us = 0, direct_max_us = 0;
    int64_t direct_log = papp_time_us();
    papp_log("spacekarting_r5: direct RGB565 compositor surfaces, 400x240, two buffers\\n");""")
    s = replace(s, "        uint16_t *px = fb[cur];", """        if (!p4g_begin(&g_present.target)) break;
        int stride = g_present.target.stride;
        uint16_t *px = g_present.target.pixels;
        if (stride != W) {
            papp_log("spacekarting_r5: unexpected surface stride %d\\n", stride);
            break;
        }""")
    s = replace(s, """        papp_sem_take(g_pres_done, PAPP_WAIT_FOREVER);
        g_pres_buf = px;
        papp_sem_give(g_pres_go);
        cur ^= 1;""", """        if (g_show_fps && !g_icon) p4g_draw_fps(px, W, W, H, hud_fps, hud_valid);
        int64_t p0 = papp_time_us();
        int pr = p4g_end(&g_present.target);
        int64_t p1 = papp_time_us();
        int64_t cost = p1 - p0;
        direct_present_us += cost;
        if (cost > direct_max_us) direct_max_us = cost;
        if (pr == 0) {
            g_last_frame = px;
            ++direct_frames;
            if (!hud_start) hud_start = p1;
            else ++hud_frames;
            if (p1 - hud_start >= 1000000) {
                hud_fps = (unsigned)((uint64_t)hud_frames * 1000000u / (uint64_t)(p1 - hud_start));
                hud_valid = true;
                hud_frames = 0;
                hud_start = p1;
            }
        } else {
            g_last_frame = NULL;
            ++direct_errors;
        }
        if (p1 - direct_log >= 5000000) {
            unsigned n = direct_frames + direct_errors;
            papp_log("spacekarting_r5: accepted_fps %.2f errors %lu present_avg_us %ld present_max_us %ld\\n",
                     (double)direct_frames * 1000000.0 / (double)(p1 - direct_log),
                     (unsigned long)direct_errors,
                     (long)(n ? direct_present_us / n : 0), (long)direct_max_us);
            direct_frames = direct_errors = 0;
            direct_present_us = direct_max_us = 0;
            direct_log = p1;
        }
        if (pr != 0) break;""")
    s = replace(s, """    papp_sem_take(g_pres_done, 1000);
    g_pres_buf = NULL;
    papp_sem_give(g_pres_go);
    papp_thread_join(pres, PAPP_WAIT_FOREVER, NULL);
""", "")
    s = replace(s, """    papp_sem_destroy(g_pres_go);
    papp_sem_destroy(g_pres_done);
    papp_free(fb[0]);
    papp_free(fb[1]);
""", "")
    s = replace(s, "    papp_disp_surface_destroy(g_surf);", "    p4g_papp_close(&g_present);")
    for symbol in ("g_pres_done", "g_pres_go", "g_pres_buf", "presenter_main", "fb[cur]"):
        if symbol in s:
            raise RuntimeError(f"Unremoved presenter symbol: {symbol}")
    # Keep one-second aggregates in PSRAM, no SD I/O during the race.
    s = replace(s, "    int frames = 0;\n    uint32_t direct_frames", """    typedef struct {
        uint32_t elapsed_ms, frames, errors;
        uint64_t frame_us, geom_us, raster_us, update_us, scene_us, hud_us, submit_us, tris;
        uint32_t max_frame_us, sram, dma, psram;
    } profile_t;
    enum { PROFILE_CAP = 600 };
    profile_t *profile = papp_alloc(PROFILE_CAP * sizeof(profile_t), PAPP_MEM_LARGE, 64);
    profile_t accum = {0};
    unsigned profile_count = 0;
    int64_t profile_start = papp_time_us();
    int frames = 0;
    uint32_t direct_frames""")
    s = replace(s, "        int64_t cost = p1 - p0;\n        direct_present_us += cost;", """        int64_t cost = p1 - p0;
        if (profile && racing) {
            const e3d_stats *st = e3d_get_stats(e);
            ++accum.frames;
            if (pr != 0) ++accum.errors;
            uint32_t frame = (uint32_t)(p1 - now);
            accum.frame_us += frame;
            accum.geom_us += st->t_geom_us;
            accum.raster_us += st->t_raster_us;
            accum.update_us += t1 - now;
            accum.scene_us += t2 - t1;
            accum.hud_us += t4 - t3;
            accum.submit_us += cost;
            accum.tris += st->tris_drawn;
            if (frame > accum.max_frame_us) accum.max_frame_us = frame;
            accum.elapsed_ms = (uint32_t)((p1 - profile_start) / 1000);
            if (accum.frames >= 60) {
                accum.sram = papp_mem_free_size(PAPP_MEM_FAST);
                accum.dma = papp_mem_free_size(PAPP_MEM_FAST | PAPP_MEM_DMA);
                accum.psram = papp_mem_free_size(PAPP_MEM_LARGE);
                profile[profile_count++ % PROFILE_CAP] = accum;
                accum = (profile_t){0};
            }
        } else if (profile) {
            if (accum.frames) {
                accum.sram = papp_mem_free_size(PAPP_MEM_FAST);
                accum.dma = papp_mem_free_size(PAPP_MEM_FAST | PAPP_MEM_DMA);
                accum.psram = papp_mem_free_size(PAPP_MEM_LARGE);
                profile[profile_count++ % PROFILE_CAP] = accum;
            }
            accum = (profile_t){0};
        }
        direct_present_us += cost;""")
    s = replace(s, "    audio_stop();\n    e3d_destroy(e);", """    audio_stop();
    if (profile) {
        if (accum.frames) {
            accum.sram = papp_mem_free_size(PAPP_MEM_FAST);
            accum.dma = papp_mem_free_size(PAPP_MEM_FAST | PAPP_MEM_DMA);
            accum.psram = papp_mem_free_size(PAPP_MEM_LARGE);
            profile[profile_count++ % PROFILE_CAP] = accum;
        }
        FILE *f = fopen("/sd/spacekarting_r5.csv", "w");
        if (f) {
            fprintf(f, "elapsed_ms,frames,errors,mean_frame_us,mean_geom_us,mean_raster_us,mean_update_us,mean_scene_us,mean_hud_us,mean_submit_us,mean_tris,max_frame_us,sram_free,dma_sram_free,psram_free\\n");
            unsigned first = profile_count > PROFILE_CAP ? profile_count - PROFILE_CAP : 0;
            for (unsigned i = first; i < profile_count; ++i) {
                const profile_t *r = &profile[i % PROFILE_CAP];
                double n = r->frames;
                fprintf(f, "%lu,%lu,%lu,%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%.2f,%lu,%lu,%lu,%lu\\n",
                    (unsigned long)r->elapsed_ms, (unsigned long)r->frames, (unsigned long)r->errors,
                    r->frame_us/n, r->geom_us/n, r->raster_us/n, r->update_us/n, r->scene_us/n, r->hud_us/n, r->submit_us/n, r->tris/n,
                    (unsigned long)r->max_frame_us, (unsigned long)r->sram, (unsigned long)r->dma, (unsigned long)r->psram);
            }
            fclose(f);
        } else papp_log("spacekarting_r5: profile file open failed\\n");
        papp_free(profile);
    }
    e3d_destroy(e);""")
    return s

def benchmark(s):
    # Identical logical time per frame, identical race seed and settings.
    # Real wall times still measured by the existing profiler.
    s=replace(s,"    papp_random(&seed, sizeof(seed));","    seed = 0x3271a9b5u;")
    s=replace(s,"    srand((unsigned)papp_time_us());", """    srand(0x3271a9b5u);
    g_auto = g_race_now = true;
    g_track = 0; g_driver = 0; g_rivals = 3; g_laps = 5; g_level = 1;
    g_show_fps = true;
    nosound = false; g_sound_on = true;
    g_host_need = 0; g_join_auto = false; g_icon = false; secs = 0;""")
    s=replace(s,"    int frames = 0;\n    uint32_t direct_frames","    unsigned bench_frames = 0;\n    int frames = 0;\n    uint32_t direct_frames")
    s=replace(s,"        if (dt > 0.1f)\n            dt = 0.1f;", "        dt = 2.f * TICK_DT; /* two physics ticks per rendered frame */")
    s=replace(s,"        input_t in = read_input(g_surf);","        input_t in = {0}; /* same workload; system exit still honored */")
    s=replace(s,"        if (pr != 0) break;", "        if (pr != 0 || (racing && ++bench_frames >= 2400)) break;")
    # Avoid real race record persistence in benchmark.
    s=replace(s,"            check_records();","            /* benchmark: do not update records */")
    s=replace(s,"    settings_io(false);\n    records_io(false);","    /* fixed settings: do not read user profiles */")
    s=replace(s,"    if (!nosound)\n        audio_start();","    bool bench_audio = !nosound && audio_start();")
    s=replace(s,"    unsigned bench_frames = 0;","    unsigned bench_frames = 0;\n    uint32_t bench_hash=2166136261u;")
    s=replace(s,"            accum.tris += st->tris_drawn;","""            accum.tris += st->tris_drawn;
            bench_hash=(bench_hash ^ g_w.tick)*16777619u;
            bench_hash=(bench_hash ^ g_w.rng)*16777619u;
            bench_hash=(bench_hash ^ (uint32_t)st->tris_drawn)*16777619u;""")
    s=replace(s,"    audio_stop();\n    if (profile)", """    audio_stop();
    FILE *status_file=fopen("/sd/spacekarting_r5_status.txt","w");
    if(status_file){
        fprintf(status_file,"frames=%u\\ntick=%lu\\nrng=%lu\\nworkload_hash=%08lx\\nchip_rev=%d\\naudio_started=%d\\nprofile_allocated=%d\\ncomplete=%d\\n",
            bench_frames,(unsigned long)g_w.tick,(unsigned long)g_w.rng,
            (unsigned long)bench_hash,papp_chip_rev(),bench_audio,profile!=NULL,bench_frames==2400);
        fclose(status_file);
    }
    if (profile)""")
    return s
