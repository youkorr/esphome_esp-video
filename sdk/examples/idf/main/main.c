/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * Headless ESP-IDF example: examples/hello's frame 120 times into a buffer,
 * then the time and a hash of the last frame in the log. */
#include "hello.h"
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
void app_main(void){
    uint16_t *fb=heap_caps_malloc(HELLO_W*HELLO_H*2,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
    if(!fb)fb=heap_caps_malloc(HELLO_W*HELLO_H*2,MALLOC_CAP_8BIT);
    hello_scene *h=hello_create(2);
    if(!fb||!h){ESP_LOGE("p4g","Allocation failed");hello_free(h);heap_caps_free(fb);return;}
    int64_t start=esp_timer_get_time();for(unsigned i=0;i<120;++i)hello_draw(h,fb,HELLO_W,i);
    int64_t elapsed=esp_timer_get_time()-start;uint32_t hash=2166136261u;
    for(unsigned i=0;i<HELLO_W*HELLO_H;++i)hash=(hash^fb[i])*16777619u;
    ESP_LOGI("p4g","120 frames, %lld us, last RGB565 hash %08lx",(long long)elapsed,(unsigned long)hash);
    hello_free(h);heap_caps_free(fb);
}
