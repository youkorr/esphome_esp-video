/* ESP32-P4 3D SDK preview, RGB565 material sampling. */
#pragma once
#include "e3d.h"
static inline bool p4g_material_valid(const e3d_material *m){
    if(!m||!m->width||!m->height||m->width>256||m->height>256||
       !m->levels||m->levels>E3D_MATERIAL_LEVELS||m->filter>E3D_FILTER_BILINEAR)return false;
    for(unsigned i=0;i<m->levels;++i)if(!m->pixels[i])return false;
    return true;
}
static inline uint16_t p4g_material_lerp(uint16_t a,uint16_t b,unsigned k){
    unsigned ik=255-k;
    unsigned r=((a>>11)*ik+(b>>11)*k+127)/255;
    unsigned g=(((a>>5)&63)*ik+((b>>5)&63)*k+127)/255;
    unsigned bl=((a&31)*ik+(b&31)*k+127)/255;
    return (uint16_t)((r<<11)|(g<<5)|bl);
}
static inline uint16_t p4g_material_lit(uint16_t c,unsigned l){
    unsigned r=((c>>11)*l+127)/255;
    unsigned g=(((c>>5)&63)*l+127)/255;
    unsigned b=((c&31)*l+127)/255;
    return (uint16_t)((r<<11)|(g<<5)|b);
}
static inline uint16_t p4g_material_sample(const e3d_material *m,unsigned mip,unsigned u,unsigned v){
    if(mip>=m->levels)mip=m->levels-1;
    unsigned w=m->width>>mip,h=m->height>>mip;
    if (!w) w = 1;
    if (!h) h = 1;
    if (u > 255) u = 255;
    if (v > 255) v = 255;
    unsigned x=u*(w-1),y=v*(h-1);
    const uint16_t *p=m->pixels[mip];
    if(m->filter==E3D_FILTER_NEAREST)return p[((y+127)/255)*w+(x+127)/255];
    unsigned ix=x/255,iy=y/255,ax=x%255,ay=y%255;
    unsigned jx=ix+1<w?ix+1:ix,jy=iy+1<h?iy+1:iy;
    return p4g_material_lerp(p4g_material_lerp(p[iy*w+ix],p[iy*w+jx],ax),
                             p4g_material_lerp(p[jy*w+ix],p[jy*w+jx],ax),ay);
}
