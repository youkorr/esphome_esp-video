/* Neutral example, no board dependencies. */
#pragma once
#include "e3d.h"
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define DEMO_W 400
#define DEMO_H 240
#define TEXELS 5440
typedef struct {e3d_t *engine;e3d_mesh *mesh;uint16_t tex[3][TEXELS];} demo_scene;
static const uint8_t demo_uv[4][2]={{0,0},{255,0},{255,255},{0,255}};
static const unsigned demo_offsets[4]={0,4096,5120,5376};
static uint16_t demo_rgb(unsigned r,unsigned g,unsigned b){return (uint16_t)(((r&248)<<8)|((g&252)<<3)|(b>>3));}
static uint16_t demo_avg(uint16_t a,uint16_t b,uint16_t c,uint16_t d){
    unsigned r=((a>>11)+(b>>11)+(c>>11)+(d>>11)+2)/4;
    unsigned g=(((a>>5)&63)+((b>>5)&63)+((c>>5)&63)+((d>>5)&63)+2)/4;
    unsigned bl=((a&31)+(b&31)+(c&31)+(d&31)+2)/4;
    return (uint16_t)((r<<11)|(g<<5)|bl);
}
static void demo_free(demo_scene *d){
    if(!d)return;
    if(d->engine)e3d_destroy(d->engine);
    if(d->mesh)e3d_mesh_free(d->mesh);
    free(d);
}
static demo_scene *demo_create(int threads){
    demo_scene *d=calloc(1,sizeof(*d));
    if(!d)return NULL;
    d->engine=e3d_create(DEMO_W,DEMO_H,threads);d->mesh=e3d_mesh_create(4,2);
    if(!d->engine||!d->mesh){demo_free(d);return NULL;}
    const float p[4][3]={{0,1,-1},{0,1,1},{0,-1,1},{0,-1,-1}};
    memcpy(d->mesh->pos,p,sizeof(p));
    d->mesh->tris[0]=(e3d_tri){.v={0,1,2},.r=255,.g=255,.b=255};
    d->mesh->tris[1]=(e3d_tri){.v={0,2,3},.r=255,.g=255,.b=255};
    e3d_mesh_finish(d->mesh,60.f);
    e3d_params *par=e3d_params_get(d->engine);
    par->clear_rgb565=0x1106;par->shadows=false;par->ambient=.55f;par->diffuse=.45f;par->specular=.10f;
    e3d_set_focal(d->engine,220.f);
    e3d_light *light=e3d_light_get(d->engine);
    light->pos[0]=1;light->pos[1]=4;light->pos[2]=-2;light->r=light->g=light->b=255;
    for(unsigned m=0;m<3;++m){
        for(unsigned y=0;y<64;++y)for(unsigned x=0;x<64;++x){
            unsigned r=100,g=115,b=126;
            if(m==2){r=12;g=100;b=130;if(x%16<3||y%16<3){r=85;g=240;b=255;}}
            else if(x%16==0||y%16==0){r=23;g=30;b=38;}
            else if(x%16==1||y%16==1){r=175;g=190;b=197;}
            else if(((x/16)+(y/16))&1){r+=26;g+=18;b+=10;}
            if(m<2&&(x%16==4&&y%16==4)){r=215;g=220;b=225;}
            d->tex[m][y*64+x]=demo_rgb(r,g,b);
        }
        for(unsigned level=1;level<4;++level){
            unsigned n=64>>level,prev=n*2;
            uint16_t *src=d->tex[m]+demo_offsets[level-1],*dst=d->tex[m]+demo_offsets[level];
            for(unsigned y=0;y<n;++y)for(unsigned x=0;x<n;++x){
                unsigned i=2*y*prev+2*x;
                dst[y*n+x]=demo_avg(src[i],src[i+1],src[i+prev],src[i+prev+1]);
            }
        }
        e3d_material material={.width=64,.height=64,.levels=4,
            .filter=m==0?E3D_FILTER_NEAREST:E3D_FILTER_BILINEAR,.emission=m==2?255:0};
        for(unsigned i=0;i<4;++i)material.pixels[i]=d->tex[m]+demo_offsets[i];
        if(!e3d_material_set(d->engine,m,&material)){demo_free(d);return NULL;}
    }
    return d;
}
static void demo_draw(demo_scene *d,uint16_t *fb,int stride,unsigned frame){
    e3d_begin(d->engine,fb,stride);
    for(unsigned m=0;m<3;++m){
        e3d_object o;e3d_object_init(&o,d->mesh);o.flags=E3D_DOUBLE_SIDED|E3D_NO_SHADOW;
        e3d_object_set_material(&o,m,demo_uv,4);
        e3d_mat r;e3d_move(&o.m,6.f,0.f,((int)m-1)*3.1f);
        e3d_rotate(&r,0,24.f*sinf(frame*.018f),0);e3d_mul(&o.m,&r);e3d_draw(d->engine,&o);
    }
    e3d_end(d->engine);
    e3d_text(fb,stride,DEMO_W,DEMO_H,8,8,"ESP32 P4 3D SDK",0xffff,2);
    e3d_text(fb,stride,DEMO_W,DEMO_H,32,175,"NEAREST",0xffff,1);
    e3d_text(fb,stride,DEMO_W,DEMO_H,168,175,"BILINEAR",0xffff,1);
    e3d_text(fb,stride,DEMO_W,DEMO_H,282,175,"EMISSION",0x6fff,1);
}
