/* R13 native autonomous combat scene. Original assets. */
#include "e3d.h"
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#ifndef R13_HOST
#include "p4g_papp.h"
#include "p4g_fps_hud.h"
#endif
#ifndef R13_W
#define R13_W 400
#endif
#define W R13_W
#define H (W*3/5)
#define F (W*11/20)
#define Q 256
#define FRAMES 1800
#ifndef R13_SPRITES
#define R13_SPRITES 0
#endif
#ifndef R13_FAST_MAP
#define R13_FAST_MAP 1
#endif

#define CAMERA_Y .65f
#define CAMERA_PITCH -7.f
typedef struct {
    int pos;
    uint16_t *atlas;
    uint32_t *rays;
} tunnel_t;

static int clampi(int v,int lo,int hi){return v<lo?lo:v>hi?hi:v;}
static uint16_t rgb(int r,int g,int b){
    return (uint16_t)(((clampi(r,0,255)&248)<<8)|((clampi(g,0,255)&252)<<3)|(clampi(b,0,255)>>3));
}
static uint16_t shade(uint16_t c,int a){
    return (uint16_t)(((((c>>11)&31)*a/256)<<11)|((((c>>5)&63)*a/256)<<5)|((c&31)*a/256));
}
static int pattern(int x,int y){return (int)(((uint32_t)x*1664525u^(uint32_t)y*2246822519u)>>27);}
/* Original industrial atlas: five materials, eight lighting levels,
 * four mip levels; 425 KiB. Baked panel bevels and lighting, no mesh UV. */
enum { LEVELS=8, MIP_TEXELS=5440, MATERIALS=5, ATLAS_SIZE=MATERIALS*LEVELS*MIP_TEXELS };
static const int mip_offset[4]={0,4096,5120,5376};
static uint16_t material(int mat,int x,int y){
    int n=(pattern(x,y)-15)/3,r,g,b;
    if(mat==0){
        /* Warm, ribbed metal deck with two dark maintenance channels. */
        r=96;g=89;b=77;
        if(y%32<2||x<2){r=37;g=40;b=42;}
        else if(y%32==2||x==2){r=138;g=130;b=113;}
        else if((y>=8&&y<15)||(y>=48&&y<55)){
            int q=(x%4<2)?25:51;r=q;g=q+1;b=q+2;
        }
        else if(x>45&&x<56&&y>29&&y<35){r=151;g=142;b=111;}
        int light=28-abs(x-18);r+=light;g+=light;b+=light;
    }else if(mat==1){
        /* Ceiling trusses, service cables and warm fixtures. */
        r=34;g=52;b=56;
        if(x<8||y<5||y>58){r=22;g=32;b=35;}
        else if(x<12||y<8||y>55){r=60;g=77;b=78;}
        else if(abs(y-16-(x-32)/5)<2||abs(y-42+(x-32)/7)<2){r=15;g=28;b=33;}
        if(x>17&&x<35&&y>27&&y<33){r=173;g=151;b=104;}
    }else if(mat==2||mat==3){
        /* Recessed observation panels. These are opaque painted windows,
         * not a second 3D scene. Offset ribs give an industrial diagonal. */
        int xx=(x+(mat==3?y/5:0))&63;
        r=50;g=70;b=75;
        if(xx<5||xx>59||y<5||y>58){r=23;g=39;b=43;}
        else if(xx<9||xx>55||y<9||y>54){r=83;g=103;b=105;}
        else if(y>14&&y<46&&xx>11&&xx<53){
            r=52+y/5;g=71+y/6;b=83+y/5;
            if(y>39&&((xx/6)%3==0)){r=38;g=56;b=68;}
        }
        if(xx>=10&&xx<=12&&y>12&&y<50){r=26;g=44;b=48;}
        if(xx>23&&xx<41&&y>=6&&y<9){r=123;g=117;b=86;}
    }else{
        /* Lower angled plinth, access grilles and warm footlights. */
        r=64;g=75;b=76;
        if(x<4||y<3||y>60){r=26;g=38;b=41;}
        else if(x<7||y<6){r=95;g=109;b=108;}
        if(y>20&&y<45&&x>14&&x<44){r=x%5<2?25:57;g=r+10;b=r+11;}
        if(x>48&&x<57&&y>12&&y<18){r=193;g=162;b=92;}
    }
    return rgb(r+n,g+n,b+n);
}
static uint16_t avg4(uint16_t a,uint16_t b,uint16_t c,uint16_t d){
    unsigned r=(a>>11)+(b>>11)+(c>>11)+(d>>11);
    unsigned g=((a>>5)&63)+((b>>5)&63)+((c>>5)&63)+((d>>5)&63);
    unsigned bl=(a&31)+(b&31)+(c&31)+(d&31);
    return (uint16_t)(((r+2)/4<<11)|((g+2)/4<<5)|((bl+2)/4));
}
static void init_atlas(uint16_t *atlas){
    for(int m=0;m<MATERIALS;++m)for(int l=0;l<LEVELS;++l){
        uint16_t *p=atlas+(m*LEVELS+l)*MIP_TEXELS;
        for(int y=0;y<64;++y)for(int x=0;x<64;++x)
            p[y*64+x]=shade(material(m,x,y),78+l*25);
        for(int level=1;level<4;++level){
            int n=64>>level,prev=n*2;
            uint16_t *src=p+mip_offset[level-1],*dst=p+mip_offset[level];
            for(int y=0;y<n;++y)for(int x=0;x<n;++x){
                int j=2*y*prev+2*x;
                dst[y*n+x]=avg4(src[j],src[j+1],src[j+prev],src[j+prev+1]);
            }
        }
    }
}
/* Fixed raised, downward camera. At startup intersect rays with a convex
 * eight-sided corridor: flat deck/roof, sides and four sloped chamfers.
 * Packed map: x depth Q8 (15 bits), surface UV (10), material (3),
 * local cyan rail coverage (4). A static map replaces per-frame ray math.
 * Camera and map use the same e3d pitch convention; no lateral camera drift.
 * 4 bytes/pixel = 375 KiB (400) or 540 KiB (480), read-only in PSRAM. */
static bool init_rays(uint32_t *map){
    const float angle=CAMERA_PITCH*.01745329252f,cs=cosf(angle),sn=sinf(angle);
    const float planes[][4]={
        {-1,0,2.50f,0},{1,0,3.0f,1},
        {0,1,5.0f,2},{0,-1,5.0f,2},
        {1,1,6.70f,3},{1,-1,6.70f,3},
        {-1,1,6.55f,4},{-1,-1,6.55f,4}
    };
    for(int y=0;y<H;++y)for(int x=0;x<W;++x){
        float ry=(H*.5f-y-.5f)/F,rz=(x+.5f-W*.5f)/F;
        float dx=cs-sn*ry,dy=sn+cs*ry,dz=rz;
        float best=1e9f;int face=-1;
        for(int i=0;i<8;++i){
            float denom=planes[i][0]*dy+planes[i][1]*dz;
            if(denom<=.00001f)continue;
            float hit=(planes[i][2]-planes[i][0]*CAMERA_Y)/denom;
            if(hit>0&&hit<best){best=hit;face=i;}
        }
        float dep=best*dx;
        if(face<0||dep>100.f||dep<0){map[y*W+x]=0;continue;}
        float wy=CAMERA_Y+best*dy,wz=best*dz;
        int mat=(int)planes[face][3];
        float v=mat<2?wz:wy;
        int uq=clampi((int)(dep*Q+.5f),1,32767);
        int vq=((int)floorf((v+2.f)*Q))&1023;
        int alpha=0;
        if(mat==2){
            /* Narrow rail with subpixel coverage and a soft surrounding glow. */
            float dist=fabsf(wy+.08f);
            float footprint=fmaxf(best/F,.009f);
            float cov=(.085f+footprint*1.35f-dist)/(footprint*1.35f);
            alpha=clampi((int)(cov*15.f+.5f),0,15);
        }
        map[y*W+x]=(uint32_t)uq|((uint32_t)vq<<15)|((uint32_t)mat<<25)|((uint32_t)alpha<<28);
    }
    return map[0]!=0&&map[(H-1)*W+W/2]!=0;
}
/* Re-encode the existing ray map in-place without losing any input
 * needed for shading: 15-bit aligned atlas row offset, 10-bit U phase,
 * 2-bit mip, 4-bit rail coverage, 1 valid bit. No extra per-frame memory.
 * Both paths consume the same 4 bytes/pixel; removes address arithmetic,
 * does not claim to reduce bandwidth. */
static uint32_t pack_ray(uint32_t q){
    if(!q)return 0;
    int depth=q&32767,v=(q>>15)&1023,mat=(q>>25)&7;
    int l=clampi(7-depth/(17*Q),0,7);
    int mip=depth>32*Q?3:depth>16*Q?2:depth>8*Q?1:0;
    int n=64>>mip,shift=4+mip;
    unsigned vy=((unsigned)v>>shift)&(n-1);
    unsigned base=(mat*LEVELS+l)*MIP_TEXELS+mip_offset[mip]+vy*n;
    return 0x80000000u|(base>>3)|((uint32_t)(depth&1023)<<15)|((uint32_t)mip<<25)|((q>>28)<<27);
}
static void pack_rays(uint32_t *r){for(int i=0;i<W*H;++i)r[i]=pack_ray(r[i]);}
static inline uint16_t blend565(uint16_t a,uint16_t b,unsigned k){
    unsigned ik=256-k;
    unsigned r=(((a>>11)*ik+(b>>11)*k+128)>>8);
    unsigned g=((((a>>5)&63)*ik+((b>>5)&63)*k+128)>>8);
    unsigned bl=(((a&31)*ik+(b&31)*k+128)>>8);
    return (uint16_t)((r<<11)|(g<<5)|bl);
}
static void tunnel_reference(uint16_t *row,int y,int w,void *arg){
    const tunnel_t *t=arg;
    const uint32_t *ray=t->rays+y*W;
    for(int x=0;x<w;++x){
        uint32_t q=ray[x];
        if(!q){row[x]=rgb(9,17,21);continue;}
        int depth=q&32767,v=(q>>15)&1023,mat=(q>>25)&7;
        unsigned alpha=q>>28;
        int l=clampi(7-depth/(17*Q),0,7);
        int mip=depth>32*Q?3:depth>16*Q?2:depth>8*Q?1:0;
        int n=64>>mip,shift=4+mip;
        unsigned ux=((unsigned)(t->pos+depth)>>shift)&(n-1);
        unsigned vy=((unsigned)v>>shift)&(n-1);
        uint16_t col=t->atlas[(mat*LEVELS+l)*MIP_TEXELS+mip_offset[mip]+vy*n+ux];
        row[x]=alpha?blend565(col,0x6f3f,alpha*17):col;
    }
}
static void tunnel_fast(uint16_t *row,int y,int w,void *arg){
    const tunnel_t *t=arg;
    const uint32_t *ray=t->rays+y*W;
    unsigned pos=t->pos&1023;
    for(int x=0;x<w;++x){
        uint32_t q=ray[x];
        if(!q){row[x]=rgb(9,17,21);continue;}
        unsigned mip=(q>>25)&3,mask=63>>mip;
        unsigned ux=((pos+((q>>15)&1023))>>(4+mip))&mask;
        unsigned a=(q>>27)&15;
        uint16_t col=t->atlas[((q&32767)<<3)+ux];
        row[x]=a?blend565(col,0x6f3f,a*17):col;
    }
}
#ifdef R13_HOST
static bool verify_map(tunnel_t *t){
    uint16_t ref[W],opt[W];
    /* Whole image at multiple U offsets, same atlas, exact RGB565 equality. */
    for(int phase=0;phase<1024;phase+=97){
        t->pos=phase;
        for(int y=0;y<H;++y){
            uint32_t packed[W],original[W];
            uint32_t *p=t->rays+y*W;
            memcpy(original,p,sizeof(original));
            tunnel_reference(ref,y,W,t);
            for(int x=0;x<W;++x)packed[x]=pack_ray(original[x]);
            memcpy(p,packed,sizeof(packed));
            tunnel_fast(opt,y,W,t);
            memcpy(p,original,sizeof(original));
            if(memcmp(ref,opt,sizeof(ref)))return false;
        }
    }
    return true;
}
#endif
#include "combat.inc"
#ifndef R13_DUEL
#define R13_DUEL 0
#endif
#if R13_DUEL
#include "duel.inc"
static duel_assets g_duel;
#endif
static void configure(e3d_t *e,tunnel_t *t){
    e3d_set_focal(e,F);
    e3d_params *p=e3d_params_get(e);
    p->ambient=.48f;p->diffuse=.63f;p->specular=.32f;p->shininess=32;
    p->shadows=false;p->fog_density=.025f;p->fog_keep_bg=true;p->fog_rgb565=rgb(9,17,21);
    e3d_set_background_rows(e,R13_FAST_MAP?tunnel_fast:tunnel_reference,t);
}
static void scene(e3d_t *e,const r13_assets *assets,tunnel_t *t,uint16_t *px,int stride,int frame){
    t->pos=frame*100;
    e3d_camera *cam=e3d_cam(e);
    cam->pos[0]=0;cam->pos[1]=CAMERA_Y;cam->pos[2]=0;
    cam->heading=cam->tilt=0;cam->pitch=CAMERA_PITCH;
    e3d_light *light=e3d_light_get(e);
    light->pos[0]=5;light->pos[1]=2.7f;light->pos[2]=-2.8f;
    light->r=240;light->g=232;light->b=215;
    e3d_begin(e,px,stride);
#if R13_DUEL
    duel(e,assets,&g_duel,frame);
#else
    combat(e,assets,frame,0);
#endif
    e3d_end(e);
    char speed[32];snprintf(speed,sizeof(speed),"%d KPH",360+(int)(25*sinf(frame*.018f)));
    e3d_text(px,stride,W,H,8,8,R13_DUEL?"NEON DUEL":"NEON CIRCUIT",0xFFFF,2);
    e3d_text(px,stride,W,H,8,26,R13_DUEL?"GUEST: SPACE KARTING":R13_FAST_MAP?"METAL UV  AUTO":"METAL UV  REF",0x07FF,1);
    e3d_text(px,stride,W,H,W-100,H-22,speed,0xFFE0,2);
    char score[32];snprintf(score,sizeof(score),"TARGETS %02d",frame/100+(frame%100>=50));
    e3d_text(px,stride,W,H,8,H-18,score,0xFFE0,1);
}
#ifdef R13_HOST
int main(int argc,char **argv){
    tunnel_t t={0};r13_assets assets={0};
    e3d_t *e=e3d_create(W,H,1);
    uint16_t *p=calloc((W+8)*H,sizeof(*p));
    t.atlas=malloc(ATLAS_SIZE*2);t.rays=malloc(W*H*sizeof(*t.rays));
    if(!e||!p||!t.atlas||!t.rays||!init_rays(t.rays)||!assets_open(&assets))return 2;
#if R13_DUEL
    if(!duel_open(&g_duel))return 10;
    printf("R13 duel: fighter %d triangles, kart %d\n",g_duel.fighter->ntris,g_duel.kart->ntris);
#endif
    if(assets.ship->ntris!=488||!model_test())return 3;
    init_atlas(t.atlas);if(!verify_map(&t))return 7;
    if(R13_FAST_MAP)pack_rays(t.rays);configure(e,&t);
    uint16_t *untextured=malloc(W*H*2);
    if(!untextured)return 8;
    uv_enabled=false;scene(e,&assets,&t,p,W+8,44);
    for(int y=0;y<H;++y)memcpy(untextured+y*W,p+y*(W+8),W*2);
    uv_enabled=true;scene(e,&assets,&t,p,W+8,44);
    unsigned changed=0;
    for(int y=0;y<H;++y)for(int x=0;x<W;++x)changed+=p[y*(W+8)+x]!=untextured[y*W+x];
    free(untextured);
    printf("R13: UV changed %u pixels on identical frame\n",changed);
    if(!R13_DUEL&&changed<100)return 9;
    const int frames[]={0,38,44,49,50,56,66,76,99,144,156,299};
    for(unsigned i=0;i<sizeof(frames)/sizeof(frames[0]);++i){
        for(int j=0;j<(W+8)*H;++j)p[j]=0x1234;
        scene(e,&assets,&t,p,W+8,frames[i]);
        if(e3d_get_stats(e)->tris_drawn<=0)return 4;
#if R13_DUEL
        if(argc>1){   /* the same frame with the silhouettes smoothed, beside it */
            static uint16_t q[(W+8)*H];
            e3d_params_get(e)->aa=2;
            for(int j=0;j<(W+8)*H;++j)q[j]=0x1234;
            scene(e,&assets,&t,q,W+8,frames[i]);
            e3d_params_get(e)->aa=0;
            for(int y=0;y<H;++y)for(int x=W;x<W+8;++x)if(q[y*(W+8)+x]!=0x1234)return 11;
            char name[256];snprintf(name,sizeof(name),"%s/r13d_aa_%d_%03d.ppm",argv[1],W,frames[i]);
            FILE *f=fopen(name,"wb");if(!f)return 6;
            fprintf(f,"P6\n%d %d\n255\n",W,H);
            for(int y=0;y<H;++y)for(int x=0;x<W;++x){
                uint16_t c=q[y*(W+8)+x];
                unsigned char v[]={ (unsigned char)((c>>11)*255/31),
                    (unsigned char)(((c>>5)&63)*255/63),(unsigned char)((c&31)*255/31)};
                fwrite(v,1,3,f);
            }
            fclose(f);
        }
#endif
        for(int y=0;y<H;++y)for(int x=W;x<W+8;++x)
            if(p[y*(W+8)+x]!=0x1234)return 5;
        if(argc>1){
            char name[256];snprintf(name,sizeof(name),"%s/r13%s_%d_%03d.ppm",argv[1],R13_DUEL?"d":"",W,frames[i]);
            FILE *f=fopen(name,"wb");if(!f)return 6;
            fprintf(f,"P6\n%d %d\n255\n",W,H);
            for(int y=0;y<H;++y)for(int x=0;x<W;++x){
                uint16_t c=p[y*(W+8)+x];
                unsigned char v[]={ (unsigned char)((c>>11)*255/31),
                    (unsigned char)(((c>>5)&63)*255/63),(unsigned char)((c&31)*255/31)};
                fwrite(v,1,3,f);
            }
            fclose(f);
        }
    }
    printf("R13: 488 ship triangles, exact map A/B, composed model transform OK, 12 combat frames, stride guards OK\n");
    free(t.rays);free(t.atlas);free(p);assets_close(&assets);e3d_destroy(e);
    return 0;
}
#else
#if R13_DUEL
#if DUEL_SMOOTH
#define APP_ID "youkorr.neon_duel_smooth"
#define APP_NAME "Neon Duel Smooth"
#define CSV "/sd/neon_duel_smooth.csv"
#else
#define APP_ID "youkorr.neon_duel"
#define APP_NAME "Neon Duel"
#define CSV "/sd/neon_duel.csv"
#endif
#elif R13_SPRITES
/* the ship's race with 18 sprites over it, drawn in turn by nobody, the CPU and
 * the PPA (examples/sprite_bench/sprite_overlay.h); writes a status file */
#include "../sprite_bench/sprite_overlay.h"
#define APP_ID "youkorr.neon_r13_spr"
#define APP_NAME "Neon R13 Sprites CPU/PPA"
#define CSV "/sd/neon_r13_spr.csv"
#define STATUS "/sd/neon_r13_spr_status.txt"
#elif !R13_FAST_MAP
#define APP_ID "youkorr.neon_r13_ref480"
#define APP_NAME "Neon R13 REF 480"
#define CSV "/sd/neon_r13_ref480.csv"
#elif R13_W == 480
#define APP_ID "youkorr.neon_r13_480"
#define APP_NAME "Neon R13 UV 480"
#define CSV "/sd/neon_r13_480.csv"
#else
#define APP_ID "youkorr.neon_r13_400"
#define APP_NAME "Neon R13 UV 400"
#define CSV "/sd/neon_r13_400.csv"
#endif
PAPP_MANIFEST(.id=APP_ID,.name=APP_NAME,.version=PAPP_APP_VERSION,.main_stack=16384);
typedef struct{uint32_t n;uint64_t time,geometry,raster,present,aa_us;uint32_t dma,tri,aa;} sample_t;
int main(int argc,char **argv){
    (void)argc;(void)argv;
    p4g_papp display={0};tunnel_t t={0};
    e3d_t *e=NULL;r13_assets assets={0};
    sample_t *samples=NULL;int rc=1,used=0;
    if(!p4g_papp_open(&display,W,H,PAPP_SCALE_FIT_ASPECT))goto done;
    e=e3d_create(W,H,2);
    if(!e||!assets_open(&assets))goto done;
#if R13_DUEL
    if(!duel_open(&g_duel))goto done;
#endif
    t.atlas=papp_alloc(ATLAS_SIZE*2,PAPP_MEM_LARGE,64);
    t.rays=papp_alloc(W*H*sizeof(*t.rays),PAPP_MEM_LARGE,64);
    if(!t.atlas||!t.rays||!init_rays(t.rays))goto done;init_atlas(t.atlas);
    if(R13_FAST_MAP)pack_rays(t.rays);
    samples=papp_alloc(64*sizeof(*samples),PAPP_MEM_LARGE,64);
    if(!samples)goto done;
    memset(samples,0,64*sizeof(*samples));configure(e,&t);rc=0;
    sample_t a={0};unsigned fps=0;
#if R13_SPRITES
    static spr_overlay ov;
    if(!spr_overlay_init(&ov)){rc=5;goto done;}
#endif
    for(int frame=0;frame<FRAMES&&!papp_exit_requested();++frame){
        int64_t start=papp_time_us();
#if R13_DUEL
        /* 300 frames without smoothing, 300 with the silhouettes smoothed, in turn */
        int aa=(frame/300)%2?2:0;
        e3d_params_get(e)->aa=(uint8_t)aa;
        if(a.n&&a.aa!=(uint32_t)aa){a.dma=papp_mem_free_size(PAPP_MEM_FAST|PAPP_MEM_DMA);
            samples[used++]=a;a=(sample_t){0};}
        a.aa=(uint32_t)aa;
#endif
        if(!p4g_begin(&display.target)){rc=2;break;}
        scene(e,&assets,&t,display.target.pixels,display.target.stride,frame);
#if R13_SPRITES
        spr_overlay_draw(&ov,display.target.pixels,display.target.stride,W,H,&display);
#endif
        p4g_draw_fps(display.target.pixels,display.target.stride,W,H,fps,fps>0);
        int64_t p0=papp_time_us();
        int pr=p4g_end(&display.target);
        int64_t p1=papp_time_us();
        if(pr){rc=3;break;}
#if R13_SPRITES
        spr_overlay_frame(&ov,p1-start);
#endif
        const e3d_stats *st=e3d_get_stats(e);
        ++a.n;a.time+=p1-start;a.present+=p1-p0;a.geometry+=st->t_geom_us;a.raster+=st->t_raster_us;a.tri+=st->tris_drawn;a.aa_us+=st->t_aa_us;
        if(a.n==60){a.dma=papp_mem_free_size(PAPP_MEM_FAST|PAPP_MEM_DMA);
            uint32_t keep_aa=a.aa;
            samples[used++]=a;fps=(unsigned)(a.n*1000000ull/a.time);a=(sample_t){0};a.aa=keep_aa;}
    }
    if(a.n){a.dma=papp_mem_free_size(PAPP_MEM_FAST|PAPP_MEM_DMA);samples[used++]=a;}
    FILE *f=fopen(CSV,"w");
    if(f){
        fprintf(f,"frames,mean_frame_us,mean_geom_us,mean_raster_us,mean_present_us,mean_tris,dma_free,aa,mean_aa_us\n");
        for(int i=0;i<used;++i){sample_t *s=&samples[i];double n=s->n;
            fprintf(f,"%lu,%.2f,%.2f,%.2f,%.2f,%.2f,%lu,%lu,%.2f\n",(unsigned long)s->n,s->time/n,s->geometry/n,s->raster/n,s->present/n,s->tri/n,(unsigned long)s->dma,(unsigned long)s->aa,s->aa_us/n);}
        fclose(f);
    }else{papp_log("R13: CSV open failed\n");rc=4;}
#if R13_SPRITES
    f=fopen(STATUS,"w");
    if(f){fprintf(f,"app=%s\n",APP_ID);spr_overlay_report(&ov,f);fclose(f);}
    spr_overlay_free(&ov);
#endif
done:
    if(samples)papp_free(samples);if(t.atlas)papp_free(t.atlas);if(t.rays)papp_free(t.rays);
    if(e)e3d_destroy(e);assets_close(&assets);
#if R13_DUEL
    duel_close(&g_duel);
#endif
    p4g_papp_close(&display);
    return rc;
}
#endif
