#include "e3d.h"
#include "e3d_material_sample.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do{if(!(x)){fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#x);return 1;}}while(0)
enum {W=160,H=96,S=W+8};
static e3d_mesh *quad(void){
    e3d_mesh *m=e3d_mesh_create(4,2);if(!m)return NULL;
    const float p[4][3]={{0,1,-1},{0,1,1},{0,-1,1},{0,-1,-1}};memcpy(m->pos,p,sizeof(p));
    m->tris[0]=(e3d_tri){.v={0,1,2},.r=255,.g=255,.b=255};
    m->tris[1]=(e3d_tri){.v={0,2,3},.r=255,.g=255,.b=255};e3d_mesh_finish(m,60.f);return m;
}
int main(void){
    const uint16_t colors[]={0xf800,0x07e0,0x001f,0xffff};
    const uint16_t blue[]={0x001f},red[]={0xf800},green[]={0x07e0};
    e3d_material m={.pixels={colors,blue},.width=2,.height=2,.levels=2};
    CHECK(p4g_material_valid(&m));CHECK(p4g_material_sample(&m,0,0,0)==colors[0]);
    CHECK(p4g_material_sample(&m,0,255,255)==colors[3]);CHECK(p4g_material_sample(&m,1,255,255)==blue[0]);
    m.filter=E3D_FILTER_BILINEAR;CHECK(p4g_material_sample(&m,0,255,0)==colors[1]);
    CHECK(p4g_material_sample(&m,0,0,255)==colors[2]);CHECK(p4g_material_sample(&m,0,128,128)!=colors[0]);
    CHECK(p4g_material_sample(&m,1,128,128)==blue[0]);
    CHECK(p4g_material_lit(0xffff,0)==0&&p4g_material_lit(0x07e0,255)==0x07e0);
    e3d_t *e=e3d_create(W,H,1);CHECK(e);e3d_mesh *mesh=quad();CHECK(mesh);
    e3d_set_focal(e,90.f);e3d_params *par=e3d_params_get(e);
    par->clear_rgb565=0;par->shadows=false;par->ambient=0;par->diffuse=0;par->specular=0;
    e3d_material r={.pixels={red},.width=1,.height=1,.levels=1,.emission=255};
    e3d_material g={.pixels={green},.width=1,.height=1,.levels=1,.emission=255};
    CHECK(!e3d_material_set(e,E3D_MATERIAL_SLOTS,&r));CHECK(e3d_material_set(e,0,&r)&&e3d_material_set(e,1,&g));
    e3d_material bad=r;bad.width=0;CHECK(!e3d_material_set(e,0,&bad));
    const uint8_t uv[4][2]={{0,0},{255,0},{255,255},{0,255}};
    e3d_object a,b;e3d_object_init(&a,mesh);e3d_object_init(&b,mesh);
    a.flags=b.flags=E3D_DOUBLE_SIDED|E3D_NO_SHADOW;
    CHECK(!e3d_object_set_material(&a,0,uv,3));CHECK(e3d_object_set_material(&a,0,uv,4));
    CHECK(e3d_object_set_material(&b,1,uv,4));e3d_move(&a.m,6.f,0,0);e3d_move(&b.m,4.f,0,0);
    uint16_t *fb=malloc(S*H*2);CHECK(fb);for(int i=0;i<S*H;++i)fb[i]=0x1234;
    e3d_begin(e,fb,S);CHECK(!e3d_material_set(e,0,NULL));
    e3d_draw(e,&b);e3d_draw(e,&a);e3d_end(e);
    CHECK(e3d_get_stats(e)->tris_drawn>0);CHECK(fb[(H/2)*S+W/2]==0x07e0);
    for(int y=0;y<H;++y)for(int x=W;x<S;++x)CHECK(fb[y*S+x]==0x1234);
    e3d_move(&b.m,5.f,0,2.f);e3d_move(&a.m,5.f,0,-2.f);
    e3d_begin(e,fb,S);e3d_draw(e,&a);e3d_draw(e,&b);e3d_end(e);unsigned nr=0,ng=0;
    for(int y=0;y<H;++y)for(int x=0;x<W;++x){nr+=fb[y*S+x]==0xf800;ng+=fb[y*S+x]==0x07e0;}
    CHECK(nr>100&&ng>100);CHECK(e3d_material_set(e,0,NULL));CHECK(e3d_object_set_material(&a,0,NULL,0));
    e3d_move(&a.m,5,0,0);a.flags|=E3D_UNLIT;e3d_begin(e,fb,S);e3d_draw(e,&a);e3d_end(e);
    CHECK(fb[(H/2)*S+W/2]==0xffff);
    printf("Material sampling, validation, depth, two slots, emission and legacy path: OK (%u red, %u green pixels)\n",nr,ng);
    free(fb);e3d_destroy(e);e3d_mesh_free(mesh);return 0;
}
