/* SCARAB X-9 - original time-trial arcade racer, SDK 0.9 K60E.
 * Simulation fixed 120 Hz, presentation independent. No proprietary assets. */
#include "e3d.h"
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#ifndef SCARAB_HOST
#include "p4g_papp.h"
#include "p4g_fps_hud.h"
#endif
#ifndef SCARAB_W
#define SCARAB_W 400
#endif
#ifndef SCARAB_BENCH
#define SCARAB_BENCH 0
#endif
#define W SCARAB_W
#define H (W*3/5)
#define F (W*.55f)
#define SHIP_X 7.f
#define STEP (1.f/120.f)
#define GATES 24
#define GAP 29.f
#define OPENING 1.65f
#define TRACK_HALF 6.f
#include "model.inc"
typedef struct{
    float distance,z,vz,roll,speed,energy,shield,elapsed,flash;
    int next,passed,missed,score,ticks;bool done,won,boosting;
} race;
typedef struct{float steer;bool boost,restart;} controls;
typedef struct{e3d_mesh *ship,*cube,*core;} assets;
typedef struct{uint16_t sky[H];int edge[H],period[H],phase[H];} landscape;
static float clampf(float x,float a,float b){return x<a?a:x>b?b:x;}
static uint16_t rgb(int r,int g,int b){return (uint16_t)(((r&248)<<8)|((g&252)<<3)|(b>>3));}
static float gate_z(int i){static const float lane[]={0,-3.0f,-1.5f,2.9f,1.3f,-2.8f,0,3.0f};return lane[i&7];}
static float gate_x(int i){return 34.f+i*GAP;}
static void reset(race *s){*s=(race){.speed=23.f,.energy=100.f,.shield=100.f};}
static void tick(race *s,controls in){
    if(s->done)return;
    s->ticks++;s->elapsed+=STEP;
    s->boosting=in.boost&&s->energy>1.f;
    float target=s->boosting?37.f:25.f;
    s->energy=clampf(s->energy+(s->boosting?-27.f:15.f)*STEP,0.f,100.f);
    s->speed+=(target-s->speed)*2.8f*STEP;
    float want=clampf(in.steer,-1.f,1.f)*8.8f;
    s->vz+=(want-s->vz)*7.f*STEP;
    s->z=clampf(s->z+s->vz*STEP,-4.8f,4.8f);
    s->roll+=(-s->vz*2.7f-s->roll)*7.f*STEP;
    s->distance+=s->speed*STEP;
    s->flash=fmaxf(0.f,s->flash-STEP);
    while(s->next<GATES&&gate_x(s->next)-s->distance<=SHIP_X){
        if(fabsf(s->z-gate_z(s->next))<=OPENING){
            s->passed++;s->score+=100+(s->boosting?50:0);
            s->energy=clampf(s->energy+7.f,0.f,100.f);
        }else{
            s->missed++;s->shield=fmaxf(0.f,s->shield-20.f);
            s->speed*=.65f;s->flash=.5f;
        }
        s->next++;
    }
    if(s->shield<=0.f||s->elapsed>=60.f||s->next==GATES){
        s->done=true;s->won=s->next==GATES&&s->shield>0.f;
    }
}
static controls autopilot(const race *s){
    float dz=gate_z(s->next)-s->z;
    return (controls){.steer=clampf(dz*.85f,-1.f,1.f),.boost=fabsf(dz)<.5f&&s->energy>35.f};
}
static bool assets_open(assets *a){
    a->ship=ship_mesh();a->cube=cube_mesh();a->core=e3d_mesh_sphere(1.f,8,4,255,140,45);
    return a->ship&&a->cube&&a->core;
}
static void assets_close(assets *a){
    if(a->ship)e3d_mesh_free(a->ship);
    if(a->cube)e3d_mesh_free(a->cube);
    if(a->core)e3d_mesh_free(a->core);
}
/* Cheap horizon and perspective ground. The fixed camera has a row
 * lookup table; background callback is read-only except for its row.
 * Geometric gates and ship are depth-tested by E3D, not painted sprites. */
static void background_init(landscape *b){
    for(int y=0;y<H;y++){
        int horizon=H*39/100;
        if(y<horizon){
            int k=y*90/horizon;
            b->sky[y]=rgb(25+k,24+k*2/3,38+k/3);
            b->edge[y]=0;b->phase[y]=0;b->period[y]=0;
        }else{
            int d=y-horizon+1;
            b->sky[y]=rgb(36+d/8,34+d/9,39+d/10);
            b->edge[y]=d*3;
            b->phase[y]=(int)(F*2.7f*64.f/d);
            b->period[y]=d;
        }
    }
}
typedef struct{const landscape *bg;int travel;} background_ctx;
static void background(uint16_t *row,int y,int w,void *arg){
    const background_ctx *c=arg;const landscape *b=c->bg;
    uint16_t base=b->sky[y];
    if(!b->period[y]){
        for(int x=0;x<w;x++){
            int ridge=H*35/100-(int)((((unsigned)(x/11)*137u)^((unsigned)(x/23)*31u))&15u);
            row[x]=y>=ridge?rgb(44,40,44):base;
        }
        return;
    }
    int edge=b->edge[y],mid=w/2,phase=(b->phase[y]+c->travel)&1023;
    uint16_t road=(phase<48)?rgb(89,72,57):base;
    uint16_t cliff=rgb(72+b->period[y]/7,46+b->period[y]/10,41);
    for(int x=0;x<w;x++){
        int d=abs(x-mid);
        if(d>edge)row[x]=cliff;
        else if(d>=edge-2)row[x]=0xdc63;
        else if(d<2&&phase<300)row[x]=0xa50b;
        else row[x]=road;
    }
}
static void configure(e3d_t *e,background_ctx *bg){
    e3d_set_focal(e,F);
    e3d_camera *cam=e3d_cam(e);
    cam->pos[0]=0;cam->pos[1]=.9f;cam->pos[2]=0;cam->pitch=-7.f;cam->heading=cam->tilt=0;
    e3d_params *p=e3d_params_get(e);
    p->ambient=.58f;p->diffuse=.80f;p->specular=.52f;p->shininess=24.f;
    p->dither=true;p->aa=0;p->shadows=false;p->fog_density=.013f;
    p->fog_keep_bg=true;p->fog_rgb565=rgb(99,71,63);
    e3d_set_background_rows(e,background,bg);
    e3d_light *l=e3d_light_get(e);l->pos[0]=4;l->pos[1]=4;l->pos[2]=-3;l->r=255;l->g=228;l->b=195;
}
static void rect(uint16_t *px,int stride,int x,int y,int w,int h,uint16_t c){
    int x0=x<0?0:x,y0=y<0?0:y,x1=x+w>W?W:x+w,y1=y+h>H?H:y+h;
    for(int yy=y0;yy<y1;yy++)for(int xx=x0;xx<x1;xx++)px[yy*stride+xx]=c;
}
static void hud(uint16_t *px,int stride,const race *s,unsigned fps,bool bench){
    int bar=W/5;
    rect(px,stride,0,0,W,25,0x18e3);
    e3d_text(px,stride,W,H,7,5,"SCARAB X-9",0xf4a6,2);
    char info[48];snprintf(info,sizeof info,"%02d/%02d   %03d KPH",s->next,GATES,(int)(s->speed*13.f));
    e3d_text(px,stride,W,H,W/2-13,6,info,0xffff,1);
    rect(px,stride,0,H-30,W,30,0x18e3);
    e3d_text(px,stride,W,H,7,H-25,"SHIELD",0xffff,1);
    rect(px,stride,7,H-14,bar,7,0x39e7);rect(px,stride,7,H-14,(int)(bar*s->shield/100),7,0xcde3);
    e3d_text(px,stride,W,H,W-bar-7,H-25,"BOOST",0xffff,1);
    rect(px,stride,W-bar-7,H-14,bar,7,0x39e7);rect(px,stride,W-bar-7,H-14,(int)(bar*s->energy/100),7,0xfac0);
    snprintf(info,sizeof info,"%04d  %02dS",s->score,(int)fmaxf(0.f,60.f-s->elapsed));
    e3d_text(px,stride,W,H,W/2-31,H-25,info,0xffff,1);
    e3d_text(px,stride,W,H,W/2-45,H-12,bench?"AUTO BENCH":"L  BOOST  R",0xbdf7,1);
    if(s->flash>0.f)e3d_text(px,stride,W,H,W/2-33,35,"MISSED GATE",0xfbe0,1);
    if(s->done){
        rect(px,stride,W/8,H/3,W*3/4,H/3,0x18e3);
        e3d_text(px,stride,W,H,W/2-66,H/3+9,s->won?"RACE COMPLETE":"RUN FAILED",0xf4a6,2);
        snprintf(info,sizeof info,"SCORE %d  GATES %d/%d",s->score,s->passed,GATES);
        e3d_text(px,stride,W,H,W/2-63,H/3+29,info,0xffff,1);
        e3d_text(px,stride,W,H,W/2-69,H/3+46,"TOUCH OR A TO RETRY",0xbdf7,1);
    }
#ifndef SCARAB_HOST
    p4g_draw_fps(px,stride,W,H,fps,fps>0);
#else
    (void)fps;
#endif
}
static void render(e3d_t *e,const assets *a,background_ctx *bg,const race *s,uint16_t *px,int stride,unsigned fps,bool bench){
    bg->travel=(int)(s->distance*64.f);
    e3d_begin(e,px,stride);
    /* Gates span the road at varying lateral positions. Each has a dark
     * copper frame and two amber inset vertical strips. */
    for(int i=s->next;i<GATES&&i<s->next+5;i++){
        float x=gate_x(i)-s->distance,z=gate_z(i);
        if(x>135.f||x<SHIP_X-1.f)continue;
        float half=OPENING+.38f;
        int32_t col=i==s->next?0xb9753b:0x6a493c;
        object(e,a->cube,x,.0f,z-half,.23f,1.65f,.26f,0,E3D_FLAT,col);
        object(e,a->cube,x,.0f,z+half,.23f,1.65f,.26f,0,E3D_FLAT,col);
        object(e,a->cube,x,1.65f,z,.23f,.23f,half+.26f,0,E3D_FLAT,col);
        object(e,a->cube,x-.25f,.05f,z-half,.035f,1.25f,.07f,0,E3D_UNLIT,0xffb74b);
        object(e,a->cube,x-.25f,.05f,z+half,.035f,1.25f,.07f,0,E3D_UNLIT,0xffb74b);
    }
    float sy=-1.05f+.035f*sinf(s->ticks*.08f);
    object(e,a->ship,SHIP_X,sy,s->z,.83f,.83f,.83f,s->roll,0,-1);
    e3d_mat ship;model(&ship,SHIP_X,sy,s->z,.83f,.83f,.83f,s->roll);
    for(int j=-1;j<=1;j+=2){
        float p[3]={-2.63f,-.08f,j*1.35f};e3d_apply(&ship,p);
        float pulse=.23f+.025f*sinf(s->ticks*.22f+j);
        if(s->boosting)pulse+=.09f;
        object(e,a->core,p[0],p[1],p[2],.085f,pulse,pulse,s->roll,E3D_UNLIT,0xff8e29);
        object(e,a->core,p[0]-.08f,p[1],p[2],.045f,pulse*.48f,pulse*.48f,s->roll,E3D_UNLIT,0xffe6a1);
    }
    e3d_end(e);
    hud(px,stride,s,fps,bench);
}
#ifdef SCARAB_HOST
static bool snapshot(const char *dir,int n,const uint16_t *px,int stride){
    char path[512];snprintf(path,sizeof path,"%s/scarab_%04d.ppm",dir,n);
    FILE *f=fopen(path,"wb");if(!f)return false;
    fprintf(f,"P6\n%d %d\n255\n",W,H);
    for(int y=0;y<H;y++)for(int x=0;x<W;x++){
        uint16_t c=px[y*stride+x];
        unsigned char rgb8[3]={(unsigned char)((c>>11)*255/31),(unsigned char)(((c>>5)&63)*255/63),(unsigned char)((c&31)*255/31)};
        fwrite(rgb8,1,3,f);
    }
    return fclose(f)==0;
}
int main(int argc,char **argv){
    race s;reset(&s);
    for(int i=0;i<7200&&!s.done;i++)tick(&s,autopilot(&s));
    if(!s.won||s.passed<20||s.score<2000)return 2;
    reset(&s);s.z=-4.8f;s.distance=gate_x(0)-SHIP_X-.01f;
    tick(&s,(controls){0});if(s.missed!=1||s.shield!=80.f)return 3;
    reset(&s);
    assets a={0};landscape bg;background_init(&bg);background_ctx ctx={.bg=&bg};
    e3d_t *e=e3d_create(W,H,1);uint16_t *px=malloc((W+8)*H*2);
    if(!e||!px||!assets_open(&a))return 4;
    if(a.ship->ntris!=544||a.ship->open)return 5;
    configure(e,&ctx);
    for(int n=0;n<600;n++){
        tick(&s,autopilot(&s));tick(&s,autopilot(&s));
        if(n!=0&&n!=90&&n!=240&&n!=599)continue;
        for(int i=0;i<(W+8)*H;i++)px[i]=0x1234;
        render(e,&a,&ctx,&s,px,W+8,0,true);
        if(e3d_get_stats(e)->tris_drawn<=0)return 6;
        for(int y=0;y<H;y++)for(int x=W;x<W+8;x++)if(px[y*(W+8)+x]!=0x1234)return 7;
        if(argc>1&&!snapshot(argv[1],n,px,W+8))return 8;
    }
    printf("SCARAB: 544 triangle ship, closed mesh, deterministic gate race, shield damage, four frames and stride guards OK\n");
    assets_close(&a);e3d_destroy(e);free(px);return 0;
}
#else
#if SCARAB_BENCH
#define APP_ID "youkorr.scarab_x9_bench"
#define APP_NAME "SCARAB X-9 BENCH"
#define CSV "/sd/scarab_x9_bench.csv"
#else
#define APP_ID "youkorr.scarab_x9"
#define APP_NAME "SCARAB X-9"
#define CSV "/sd/scarab_x9.csv"
#endif
PAPP_MANIFEST(.id=APP_ID,.name=APP_NAME,.version=PAPP_APP_VERSION,.main_stack=16384);
static controls input(papp_surface_t *surf){
    controls in={0};papp_gamepad_t pad={0};
    if(papp_input_gamepad(0,&pad)){
        if(pad.buttons&PAPP_BTN_LEFT)in.steer=-1.f;
        else if(pad.buttons&PAPP_BTN_RIGHT)in.steer=1.f;
        else if(abs(pad.lx)>3500)in.steer=clampf(pad.lx/32767.f,-1.f,1.f);
        in.boost=(pad.buttons&(PAPP_BTN_B|PAPP_BTN_R2))||pad.rt>20000;
        in.restart=(pad.buttons&PAPP_BTN_A)!=0;
    }
    if(papp_input_key_down(0x50))in.steer=-1.f;
    if(papp_input_key_down(0x4f))in.steer=1.f;
    if(papp_input_key_down(0x2c))in.boost=true;
    if(papp_input_key_down(0x28))in.restart=true;
    papp_touch_point_t tp[3];int n=papp_disp_touch(surf,tp,3);
    for(int i=0;i<n&&i<3;i++){
        in.restart=true;
        if(tp[i].x<W/3)in.steer=-1.f;
        else if(tp[i].x>W*2/3)in.steer=1.f;
        else in.boost=true;
    }
    return in;
}
/* Non-blocking mono engine tone, time-based samples; no audio assets. */
static void sound(papp_audio_stream_t *stream,const race *s,float dt,uint32_t *phase){
    if(!stream)return;
    int16_t pcm[1024];int n=(int)(dt*22050.f);if(n>1024)n=1024;
    if(n<=0)return;
    uint32_t step=(uint32_t)((48.f+s->speed*2.3f)*194783.1f);
    int vol=s->done?0:s->boosting?1500:950;
    for(int i=0;i<n;i++){
        *phase+=step;int v=(int)(*phase>>24);
        int tri=v<128?v:255-v;
        pcm[i]=(int16_t)((tri-64)*vol/64);
    }
    (void)papp_audio_write(stream,pcm,(size_t)n,0);
}
typedef struct{unsigned n;uint64_t time,geo,raster,submit,tris;unsigned sram,dma,psram;} sample;
int main(int argc,char **argv){
    (void)argc;(void)argv;
    p4g_papp d={0};assets a={0};race s;reset(&s);
    landscape bg;background_init(&bg);background_ctx ctx={.bg=&bg};
    e3d_t *e=NULL;papp_audio_stream_t *audio=NULL;
    sample *logs=NULL;unsigned used=0,frames=0,fps=0;uint32_t phase=0;
    sample row={0};int rc=1;
    if(!p4g_papp_open(&d,W,H,PAPP_SCALE_FIT_ASPECT))goto done;
    e=e3d_create(W,H,2);
    if(!e||!assets_open(&a))goto done;
    configure(e,&ctx);
    logs=papp_alloc(120*sizeof(*logs),PAPP_MEM_LARGE,64);if(!logs)goto done;
    papp_audio_cfg_t cfg={.rate=22050,.channels=1,.format=PAPP_AUDIO_S16};
    audio=papp_audio_open(&cfg);
    bool audio_started=audio!=NULL;
    papp_input_flush();
    int64_t previous=papp_time_us();
    float accumulator=0.f;bool prev_restart=false;
    rc=0;
    while(!papp_exit_requested()&&(!SCARAB_BENCH||frames<600)){
        int64_t start=papp_time_us();
        float dt=clampf((float)(start-previous)*1e-6f,0.f,.10f);previous=start;
        controls in=SCARAB_BENCH?autopilot(&s):input(d.surface);
        if(!SCARAB_BENCH&&s.done&&in.restart&&!prev_restart)reset(&s);
        prev_restart=in.restart;
        if(SCARAB_BENCH){
            tick(&s,autopilot(&s));tick(&s,autopilot(&s));
        }else{
            accumulator+=dt;
            while(accumulator>=STEP){tick(&s,in);accumulator-=STEP;}
        }
        sound(audio,&s,dt,&phase);
        if(!p4g_begin(&d.target)){rc=2;break;}
        render(e,&a,&ctx,&s,d.target.pixels,d.target.stride,fps,SCARAB_BENCH!=0);
        int64_t p0=papp_time_us();int pr=p4g_end(&d.target);int64_t p1=papp_time_us();
        if(pr){rc=3;break;}
        const e3d_stats *st=e3d_get_stats(e);frames++;
        row.n++;row.time+=p1-start;row.geo+=st->t_geom_us;row.raster+=st->t_raster_us;row.submit+=p1-p0;row.tris+=st->tris_drawn;
        if(row.n==60){
            row.sram=papp_mem_free_size(PAPP_MEM_FAST);row.dma=papp_mem_free_size(PAPP_MEM_FAST|PAPP_MEM_DMA);row.psram=papp_mem_free_size(PAPP_MEM_LARGE);
            logs[used++%120]=row;fps=(unsigned)(row.n*1000000ull/row.time);row=(sample){0};
        }
    }
    if(row.n){
        row.sram=papp_mem_free_size(PAPP_MEM_FAST);row.dma=papp_mem_free_size(PAPP_MEM_FAST|PAPP_MEM_DMA);row.psram=papp_mem_free_size(PAPP_MEM_LARGE);
        logs[used++%120]=row;
    }
    FILE *f=fopen(CSV,"w");
    if(f){
        fprintf(f,"frames,mean_frame_us,mean_geom_us,mean_raster_us,mean_submit_us,mean_tris,sram_free,dma_free,psram_free\n");
        for(unsigned i=used>120?used-120:0;i<used;i++){
            sample *r=&logs[i%120];double n=r->n;
            fprintf(f,"%u,%.2f,%.2f,%.2f,%.2f,%.2f,%u,%u,%u\n",r->n,r->time/n,r->geo/n,r->raster/n,r->submit/n,r->tris/n,r->sram,r->dma,r->psram);
        }
        fclose(f);
    }else if(!rc)rc=4;
    f=fopen(SCARAB_BENCH?"/sd/scarab_x9_bench_status.txt":"/sd/scarab_x9_status.txt","w");
    if(f){
        fprintf(f,"frames=%u\nticks=%d\ngates=%d\npassed=%d\nmissed=%d\nscore=%d\naudio_started=%d\nchip_rev=%d\ncomplete=%d\n",frames,s.ticks,s.next,s.passed,s.missed,s.score,audio_started,papp_chip_rev(),rc==0&&(!SCARAB_BENCH||frames==600));
        fclose(f);
    }
done:
    if(audio)papp_audio_close(audio);
    if(logs)papp_free(logs);
    if(e)e3d_destroy(e);
    assets_close(&a);p4g_papp_close(&d);
    return rc;
}
#endif
