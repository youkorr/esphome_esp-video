#!/usr/bin/env python3
"""Original opt-in UV raster path for the pinned e3d revision.
Preserves 36-byte prim_t layout and old modes. Only flagged meshes enter it.
Fast projected triangles use packed per-corner u,v,light bytes; triangles
requiring near/guardband clipping keep original Gouraud shading.
"""
import sys
from pathlib import Path
def replace_once(s,old,new):
    if s.count(old)!=1:
        raise RuntimeError("Unexpected e3d source: "+old[:100])
    return s.replace(old,new,1)
def patch(root):
    root=Path(root)
    h=root/"e3d/include/e3d.h"
    c=root/"e3d/src/e3d_render.c"
    header=h.read_text()
    header=replace_once(header,"E3D_UNLIT        = 1u << 6,","E3D_TEXTURED     = 1u << 7,   /* experimental R13 metal UV */\n    E3D_UNLIT        = 1u << 6,")
    s=c.read_text()
    s=replace_once(s,"M_LINE, M_GLOW };","M_LINE, M_GLOW, M_TEXTURE };")
    # 64x64 original material: panel seams, fine etched ribs, fasteners.
    tex=[]
    for y in range(64):
        for x in range(64):
            p=182+((x*13+y*7+x*y*3)%19)
            if x%32==0 or y%32==0: p=55
            elif x%32==1 or y%32==1: p=111
            elif x%32==2 or y%32==2: p=239
            elif 8<=y%32<=13 and 7<=x%32<=23:
                p=70 if x%4<2 else 123
            elif (x%32-5)**2+(y%32-5)**2<4 or (x%32-26)**2+(y%32-26)**2<4: p=235
            tex.append(p)
    table="static const uint8_t r13_metal[4096]={\n"+",\n".join(",".join(map(str,tex[i:i+32])) for i in range(0,len(tex),32))+"\n};\n"
    s=replace_once(s,"E3D_FAST static void raster_tri(const e3d_t *e, const prim_t *p, tile_t *tl)",table+"E3D_FAST static void raster_tri(const e3d_t *e, const prim_t *p, tile_t *tl)")
    # Only use UV mode on fully projected visible triangles. Dominant-axis
    # planar UV from object-local position, bounded range fits byte.
    mark="""        if (fast) {
            push_sv(e, g, layer, mode, &sv[i0], &sv[i1], &sv[i2], rgb);
            continue;
        }"""
    new="""        if (fast) {
            int draw_mode=mode;
            /* Preserve canopy, exhaust caps and unlit effects as Gouraud. */
            if ((o->flags & E3D_TEXTURED) && mode==M_GOURAUD && tri->r>=42) {
                const float *a=mesh->pos[i0], *b=mesh->pos[i1], *c=mesh->pos[i2];
                float ax=b[0]-a[0], ay=b[1]-a[1], az=b[2]-a[2];
                float bx=c[0]-a[0], by=c[1]-a[1], bz=c[2]-a[2];
                float nx=fabsf(ay*bz-az*by), ny=fabsf(az*bx-ax*bz), nz=fabsf(ax*by-ay*bx);
                int uaxis=(nx>ny&&nx>nz)?2:0;
                int vaxis=(ny>=nx&&ny>=nz)?2:1;
                for(int k=0;k<3;++k){
                    const float *p=mesh->pos[tri->v[k]];
                    int l=(rgb[k][0]+2*rgb[k][1]+rgb[k][2])/4;
                    float u=(p[uaxis]+3.5f)*34.f, v=(p[vaxis]+3.5f)*34.f;
                    rgb[k][0]=(uint8_t)fminf(255.f,fmaxf(0.f,u));
                    rgb[k][1]=(uint8_t)fminf(255.f,fmaxf(0.f,v));
                    rgb[k][2]=(uint8_t)l;
                }
                draw_mode=M_TEXTURE;
            }
            push_sv(e, g, layer, draw_mode, &sv[i0], &sv[i1], &sv[i2], rgb);
            continue;
        }"""
    s=replace_once(s,mark,new)
    # Interpolate u*w and v*w, divide only on depth-tested fragments.
    # No extra storage in primitive, no change to non-textured modes.
    mark="    GRADS(p->r, 65536.f, r0, drdx, drdy);"
    new="""    if(mode==M_TEXTURE){
        float U[3],V[3];
        for(int k=0;k<3;++k){U[k]=(float)p->r[k]*p->w[k];V[k]=(float)p->g[k]*p->w[k];}
        GRADS(U,1.f,u0,dudx,dudy);
        GRADS(V,1.f,v0,dvdx,dvdy);
        GRADS(p->b,1.f,l0,dldx,dldy);
        float ur=u0+dudy*(py-y0),vr=v0+dvdy*(py-y0),lr=l0+dldy*(py-y0);
        for(int y=ys;y<ye;y++,xa+=dxa,xb+=dxb,row0+=W,wr+=dwdy,ur+=dudy,vr+=dvdy,lr+=dldy){
            ROW_SPAN();
            if(xs>=xe)continue;
            uint16_t *fb=tl->c+row0;
            int32_t *zb=tl->z+row0;
            float dx=(float)xs+.5f-x0;
            int32_t w=(int32_t)(wr+dwdx*dx);
            float u=ur+dudx*dx,v=vr+dvdx*dx,luma=lr+dldx*dx;
            for(int i=xs;i<xe;++i,w+=dw,u+=dudx,v+=dvdx,luma+=dldx){
                if(w<=zb[i]||w<=0)continue;
                float inv=1.f/(float)w;
                int tx=(int)fminf(255.f,fmaxf(0.f,u*inv))>>2;
                int ty=(int)fminf(255.f,fmaxf(0.f,v*inv))>>2;
                int light=(int)fminf(255.f,fmaxf(0.f,luma));
                int c=light*r13_metal[ty*64+tx]>>8;
                zb[i]=w;
                fb[i]=PACK_RGB(c,(c*105/100), (c*113/100));
            }
        }
        return;
    }
    GRADS(p->r, 65536.f, r0, drdx, drdy);"""
    # Avoid PACK_RGB overflow: clamp intensity before tinting.
    new=new.replace("int c=light*r13_metal[ty*64+tx]>>8;","int c=light*r13_metal[ty*64+tx]>>8; if(c>225)c=225;")
    s=replace_once(s,mark,new)
    h.write_text(header)
    c.write_text(s)
if __name__=="__main__":
    patch(sys.argv[1])
