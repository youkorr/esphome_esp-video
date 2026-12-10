/* HD scene with legacy HUD at logical resolution. Benchmark only.
 * Keep actual 3D pixels at 640x480; never upscale the scene from 320x240. */
#pragma once
static inline void hd_hud_begin(uint16_t *logical,const uint16_t *hd)
{
    for(int y=0;y<H;++y){
        const uint16_t *src=hd+(size_t)(2*y)*(2*W);
        uint16_t *dst=logical+(size_t)y*W;
        for(int x=0;x<W;++x)dst[x]=(x>=VX&&x<VR)?src[2*x]:0;
    }
}
static inline void hd_hud_end(const uint16_t *logical,uint16_t *hd)
{
    for(int y=0;y<H;++y){
        uint16_t *a=hd+(size_t)(2*y)*(2*W),*b=a+2*W;
        const uint16_t *src=logical+(size_t)y*W;
        for(int x=0;x<W;++x){
            uint16_t c=src[x];
            if(x<VX||x>=VR||c!=a[2*x])a[2*x]=a[2*x+1]=b[2*x]=b[2*x+1]=c;
        }
    }
}
