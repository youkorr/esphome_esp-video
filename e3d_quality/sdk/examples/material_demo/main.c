#include "demo.h"
#include <stdio.h>
#ifdef E3D_HOST
int main(int argc,char **argv){
    demo_scene *d=demo_create(1);uint16_t *fb=calloc(DEMO_W*DEMO_H,sizeof(*fb));
    if(!d||!fb){demo_free(d);free(fb);return 1;}
    demo_draw(d,fb,DEMO_W,60);int rc=e3d_get_stats(d->engine)->tris_drawn>0?0:2;
    if(argc>1){
        FILE *f=fopen(argv[1],"wb");
        if(!f)rc=3;
        else{
            fprintf(f,"P6\n%d %d\n255\n",DEMO_W,DEMO_H);
            for(int i=0;i<DEMO_W*DEMO_H;++i){
                uint16_t c=fb[i];unsigned char rgb[3]={(unsigned char)((c>>11)*255/31),
                    (unsigned char)(((c>>5)&63)*255/63),(unsigned char)((c&31)*255/31)};
                if(fwrite(rgb,1,3,f)!=3){rc=3;break;}
            }
            if(fclose(f))rc=3;
        }
    }
    demo_free(d);free(fb);return rc;
}
#else
#include "p4g_papp.h"
PAPP_MANIFEST(.id="youkorr.p4g_material_demo",.name="3D SDK Material Demo",
              .version=PAPP_APP_VERSION,.main_stack=16384);
int main(int argc,char **argv){
    (void)argc;(void)argv;p4g_papp display={0};
    if(!p4g_papp_open(&display,DEMO_W,DEMO_H,PAPP_SCALE_FIT_ASPECT))return 1;
    demo_scene *d=demo_create(2);int rc=d?0:2;
    if(d)for(unsigned frame=0;frame<1800&&!papp_exit_requested();++frame){
        if(!p4g_begin(&display.target)){rc=3;break;}
        demo_draw(d,display.target.pixels,display.target.stride,frame);
        if(p4g_end(&display.target)){rc=4;break;}
    }
    demo_free(d);p4g_papp_close(&display);return rc;
}
#endif
