#include "demo.h"
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
void app_main(void){
    uint16_t *fb=heap_caps_malloc(DEMO_W*DEMO_H*2,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
    if(!fb)fb=heap_caps_malloc(DEMO_W*DEMO_H*2,MALLOC_CAP_8BIT);
    demo_scene *d=demo_create(2);
    if(!fb||!d){ESP_LOGE("p4g","Allocation failed");demo_free(d);heap_caps_free(fb);return;}
    int64_t start=esp_timer_get_time();for(unsigned i=0;i<120;++i)demo_draw(d,fb,DEMO_W,i);
    int64_t elapsed=esp_timer_get_time()-start;uint32_t hash=2166136261u;
    for(unsigned i=0;i<DEMO_W*DEMO_H;++i)hash=(hash^fb[i])*16777619u;
    ESP_LOGI("p4g","120 frames, %lld us, last RGB565 hash %08lx",(long long)elapsed,(unsigned long)hash);
    demo_free(d);heap_caps_free(fb);
}
