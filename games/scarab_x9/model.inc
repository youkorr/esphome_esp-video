/* SCARAB X-9 procedural meshes. +X nose, +Y up, +Z right. No external assets.
 * A builder collects vertices and triangles in two static arrays, then
 * bakes them into an E3D mesh of exactly that size. */
#define MB_MAXV 2048
#define MB_MAXT 3072
typedef struct {float x,y,h,w;} section;
static float mb_pos[MB_MAXV][3];
static e3d_tri mb_tri[MB_MAXT];
static int mb_nv,mb_nt;static bool mb_over;
static int mb_lod;   /* 0 the player's ship, 1 a rival nearby, 2 a rival far away */
static void mb_begin(void){mb_nv=mb_nt=0;mb_over=false;}
static int vert(float x,float y,float z){
    if(mb_nv>=MB_MAXV){mb_over=true;return 0;}
    mb_pos[mb_nv][0]=x;mb_pos[mb_nv][1]=y;mb_pos[mb_nv][2]=z;return mb_nv++;
}
static void tri(int a,int c,int d,uint32_t col){
    if(mb_nt>=MB_MAXT){mb_over=true;return;}
    e3d_tri *t=&mb_tri[mb_nt++];memset(t,0,sizeof *t);
    t->v[0]=(uint16_t)a;t->v[1]=(uint16_t)c;t->v[2]=(uint16_t)d;
    t->r=(uint8_t)(col>>16);t->g=(uint8_t)(col>>8);t->b=(uint8_t)col;
}
static void quad(int a,int c,int d,int f,uint32_t col){tri(a,c,d,col);tri(a,d,f,col);}
static e3d_mesh *mb_bake(float crease){
    if(mb_over||!mb_nv||!mb_nt)return NULL;
    e3d_mesh *m=e3d_mesh_create(mb_nv,mb_nt);if(!m)return NULL;
    memcpy(m->pos,mb_pos,sizeof(float[3])*(size_t)mb_nv);
    for(int i=0;i<mb_nt;i++){m->tris[i].v[0]=mb_tri[i].v[0];m->tris[i].v[1]=mb_tri[i].v[1];m->tris[i].v[2]=mb_tri[i].v[2];
        m->tris[i].r=mb_tri[i].r;m->tris[i].g=mb_tri[i].g;m->tris[i].b=mb_tri[i].b;}
    e3d_mesh_finish(m,crease);return m;
}
/* A closed loft through sections: top, flanks and belly coloured apart so
 * the light reads the shape. */
static void loft(const section *s,int nr,int n,float z,uint32_t side,uint32_t top,uint32_t cap,uint32_t belly){
    int base=mb_nv;
    for(int i=0;i<nr;i++)for(int j=0;j<n;j++){
        float a=6.28318530718f*j/n;
        vert(s[i].x,s[i].y+s[i].h*cosf(a),z+s[i].w*sinf(a));
    }
    for(int i=0;i<nr-1;i++)for(int j=0;j<n;j++){
        int a=base+i*n+j,c=base+i*n+(j+1)%n;
        float mid=(j+.5f)/n;
        uint32_t col=(mid<.22f||mid>.78f)?top:(mid>.38f&&mid<.62f)?belly:side;
        quad(a,c,c+n,a+n,col);
    }
    int rear=vert(s[0].x,s[0].y,z),front=vert(s[nr-1].x,s[nr-1].y,z);
    for(int j=0;j<n;j++){
        int k=(j+1)%n;
        tri(rear,base+k,base+j,cap);
        tri(front,base+(nr-1)*n+j,base+(nr-1)*n+k,cap);
    }
}
/* Catmull-Rom through a few hand-placed sections, which are kept exactly. */
#define SMOOTHED(n,sub) (((n)-1)*(sub)+1)
static int smooth(const section *in,int n,int sub,section *out){
    int k=0;
    for(int i=0;i<n-1;i++)for(int s=0;s<sub;s++){
        const section *p0=&in[i>0?i-1:0],*p1=&in[i],*p2=&in[i+1],*p3=&in[i+2<n?i+2:n-1];
        float t=(float)s/sub,t2=t*t,t3=t2*t;
        float w0=-.5f*t3+t2-.5f*t,w1=1.5f*t3-2.5f*t2+1.f,w2=-1.5f*t3+2.f*t2+.5f*t,w3=.5f*t3-.5f*t2;
        out[k].x=w0*p0->x+w1*p1->x+w2*p2->x+w3*p3->x;
        out[k].y=w0*p0->y+w1*p1->y+w2*p2->y+w3*p3->y;
        out[k].h=fmaxf(.01f,w0*p0->h+w1*p1->h+w2*p2->h+w3*p3->h);
        out[k].w=fmaxf(.01f,w0*p0->w+w1*p1->w+w2*p2->w+w3*p3->w);
        k++;
    }
    out[k++]=in[n-1];return k;
}
static void loft_smooth(const section *s,int n,int sub,int around,float z,uint32_t side,uint32_t top,uint32_t cap,uint32_t belly){
    if(mb_lod)sub=1;
    around-=mb_lod*3;if(around<6)around=6;
    section sm[32];int k=smooth(s,n,sub,sm);loft(sm,k,around,z,side,top,cap,belly);
}
/* A convex outline in the x/z plane extruded between two heights: wings,
 * fins and pincers. sign mirrors it to the left side. */
static void slab(const float (*o)[2],int n,float y0,float y1,int sign,uint32_t under,uint32_t over,uint32_t edge,int lit_edge,uint32_t lit){
    int base=mb_nv;
    for(int k=0;k<2;k++)for(int j=0;j<n;j++)vert(o[j][0],k?y1:y0,sign*o[j][1]);
    for(int j=1;j<n-1;j++){
        if(sign>0){tri(base,base+j+1,base+j,under);tri(base+n,base+n+j,base+n+j+1,over);}
        else{tri(base,base+j,base+j+1,under);tri(base+n,base+n+j+1,base+n+j,over);}
    }
    for(int j=0;j<n;j++){
        int k=(j+1)%n;uint32_t c=j==lit_edge?lit:edge;
        if(sign>0)quad(base+j,base+k,base+n+k,base+n+j,c);else quad(base+j,base+n+j,base+n+k,base+k,c);
    }
}
/* A closed annular turbine lip with a hollow dark throat, facing -X. */
static void turbine(float x,float y,float z,float r,int n,uint32_t outer,uint32_t lip,uint32_t throat){
    n-=mb_lod*3;if(n<6)n=6;
    const float xx[4]={x,x+.26f*r/.5f,x+.32f*r/.5f,x};
    const float rr[4]={r,r*1.06f,r*.69f,r*.67f};
    const uint32_t colors[4]={outer,lip,throat,outer};
    int base=mb_nv;
    for(int i=0;i<4;i++)for(int j=0;j<n;j++){
        float a=6.28318530718f*j/n;vert(xx[i],y+rr[i]*cosf(a),z+rr[i]*sinf(a));
    }
    for(int i=0;i<4;i++)for(int j=0;j<n;j++){
        int k=(j+1)%n,m=(i+1)%4;quad(base+i*n+j,base+i*n+k,base+m*n+k,base+m*n+j,colors[i]);
    }
}
static void box(float x0,float y0,float z0,float x1,float y1,float z1,uint32_t c){
    int b=mb_nv;
    for(int i=0;i<8;i++)vert((i&1)?x1:x0,(i&2)?y1:y0,(i&4)?z1:z0);
    quad(b,b+2,b+6,b+4,c);quad(b+1,b+5,b+7,b+3,c);
    quad(b,b+4,b+5,b+1,c);quad(b+2,b+3,b+7,b+6,c);
    quad(b,b+1,b+3,b+2,c);quad(b+4,b+6,b+7,b+5,c);
}
/* An n-sided cone or cylinder along +Y, closed. */
static void column_cap(float x,float z,float y0,float y1,float r0,float r1,int n,uint32_t c,uint32_t cap,bool bottom){
    int b=mb_nv;
    for(int k=0;k<2;k++)for(int j=0;j<n;j++){
        float a=6.28318530718f*j/n,r=k?r1:r0;vert(x+r*cosf(a),k?y1:y0,z+r*sinf(a));
    }
    int bot=vert(x,y0,z),top=vert(x,y1,z);
    for(int j=0;j<n;j++){
        int k=(j+1)%n;
        quad(b+j,b+n+j,b+n+k,b+k,c);
        if(bottom)tri(bot,b+j,b+k,cap);
        tri(top,b+n+k,b+n+j,cap);
    }
}
static void column(float x,float z,float y0,float y1,float r0,float r1,int n,uint32_t c,uint32_t cap){column_cap(x,z,y0,y1,r0,r1,n,c,cap,true);}

/* ── Ships ─────────────────────────────────────────────────────────────── */
typedef struct {float x,y,z,r;} engine;
typedef struct {
    const char *name,*role;
    float top,accel,grip,shield,boost;   /* 0..1 bars on the select screen come from these */
    uint32_t glow,glow_core;
    engine eng[3];int neng;
} ship_kind;
#define SHIPS 3
static const ship_kind ship_kinds[SHIPS]={
    {"SCARAB X-9","EQUILIBRE",32.f,3.0f,8.8f,100.f,100.f,0xff8e29,0xffe6a1,{{-2.66f,-.08f,1.35f,.32f},{-2.66f,-.08f,-1.35f,.32f}},2},
    {"LANCE R-3","VITESSE",34.5f,2.6f,7.8f,80.f,110.f,0x4ad8ff,0xdaf6ff,{{-2.95f,.05f,0.f,.40f},{-2.30f,-.05f,1.05f,.18f},{-2.30f,-.05f,-1.05f,.18f}},3},
    {"BASTION K-7","BLINDAGE",29.f,3.4f,10.2f,140.f,90.f,0x9dff5c,0xeaffd0,{{-2.55f,-.02f,1.55f,.30f},{-2.55f,-.02f,-1.55f,.30f},{-2.45f,.28f,0.f,.22f}},3},
};
static void scarab_body(void){
    const section hull[]={{-2.30f,-.04f,.25f,.42f},{-1.52f,.01f,.55f,.99f},{-.10f,.06f,.56f,1.02f},{1.25f,-.03f,.32f,.63f},{2.75f,-.12f,.07f,.10f}};
    const section glass[]={{-.96f,.47f,.08f,.37f},{.12f,.52f,.30f,.47f},{1.52f,.22f,.06f,.23f}};
    const section pod[]={{-2.38f,-.08f,.49f,.49f},{-1.55f,-.08f,.48f,.49f},{.57f,-.04f,.20f,.21f}};
    static const float pincer[6][2]={{-1.55f,.80f},{-1.80f,1.90f},{-.75f,2.38f},{1.55f,1.94f},{2.18f,1.32f},{.70f,.77f}};
    loft_smooth(hull,5,2,14,0,0x353b42,0xd99a5c,0x2a3035,0x1b1f23);
    loft_smooth(glass,3,2,10,0,0x123038,0x6fb9c4,0x0e2228,0x0e2228);
    for(int j=-1;j<=1;j+=2){
        loft_smooth(pod,3,2,12,j*1.35f,0x3c434a,0xb8703c,0x1c2125,0x1c2125);
        slab(pincer,6,-.15f,.08f,j,0x1d2227,0xc97a3c,0x3a4147,2,0xffb35a);
        turbine(-2.62f,-.08f,j*1.35f,.49f,12,0x8a4a28,0xd98d4e,0x15181c);
    }
}
static void lance_body(void){
    const section hull[]={{-2.70f,.02f,.30f,.40f},{-1.70f,.06f,.44f,.58f},{.10f,.05f,.36f,.50f},{1.80f,-.02f,.18f,.26f},{3.40f,-.08f,.04f,.05f}};
    const section glass[]={{-.70f,.38f,.06f,.22f},{.40f,.42f,.20f,.27f},{1.50f,.20f,.05f,.13f}};
    const section boom[]={{-2.40f,-.05f,.20f,.20f},{-1.60f,-.05f,.20f,.20f},{.30f,-.05f,.08f,.08f}};
    static const float wing[5][2]={{-2.1f,.45f},{-2.5f,2.35f},{-1.85f,2.55f},{.4f,.75f},{.9f,.45f}};
    static const float fin[4][2]={{-2.55f,.0f},{-2.15f,.0f},{-1.2f,.0f},{-2.6f,.0f}};
    (void)fin;
    loft_smooth(hull,5,2,14,0,0x2b4a8a,0xd9dde2,0x223a6c,0x151c2a);
    loft_smooth(glass,3,2,10,0,0x4a2c08,0xffc25a,0x2a1804,0x2a1804);
    for(int j=-1;j<=1;j+=2){
        slab(wing,5,-.07f,.05f,j,0x141a24,0xc9ced6,0x2b4a8a,1,0x5fd8ff);
        loft_smooth(boom,3,2,8,j*1.05f,0x2b4a8a,0xc9ced6,0x101418,0x151c2a);
        turbine(-2.42f,-.05f,j*1.05f,.20f,8,0x2b4a8a,0x7fa6e8,0x0c0f14);
    }
    /* a single big turbine at the tail, and a dorsal fin */
    turbine(-2.92f,.05f,0.f,.42f,14,0x223a6c,0x8fb8ff,0x0c0f14);
    int b=mb_nv;
    vert(-2.5f,.30f,-.05f);vert(-1.2f,.30f,-.05f);vert(-2.6f,.95f,-.05f);
    vert(-2.5f,.30f,.05f);vert(-1.2f,.30f,.05f);vert(-2.6f,.95f,.05f);
    tri(b,b+2,b+1,0xd9dde2);tri(b+3,b+4,b+5,0xd9dde2);
    quad(b,b+1,b+4,b+3,0x2b4a8a);quad(b+1,b+2,b+5,b+4,0x5fd8ff);quad(b+2,b,b+3,b+5,0x2b4a8a);
}
static void bastion_body(void){
    const section hull[]={{-2.30f,.0f,.42f,.80f},{-1.60f,.06f,.62f,1.22f},{.40f,.08f,.62f,1.25f},{1.70f,.0f,.42f,.95f},{2.55f,-.08f,.16f,.40f}};
    const section glass[]={{-.40f,.62f,.08f,.40f},{.50f,.66f,.20f,.52f},{1.35f,.40f,.06f,.34f}};
    const section pod[]={{-2.30f,-.02f,.40f,.42f},{-1.30f,-.02f,.44f,.46f},{1.10f,-.04f,.30f,.32f},{1.80f,-.06f,.14f,.16f}};
    loft_smooth(hull,5,2,14,0,0x3a3d36,0x8a9a5b,0x2c2f2a,0x1a1c18);
    loft_smooth(glass,3,2,10,0,0x0f2a18,0x7fd08c,0x0b1c10,0x0b1c10);
    for(int j=-1;j<=1;j+=2){
        loft_smooth(pod,4,2,12,j*1.55f,0x34372f,0x9aa86a,0x1c1e19,0x1c1e19);
        turbine(-2.48f,-.02f,j*1.55f,.40f,12,0x5a5f48,0xc2cc8a,0x121410);
        box(-1.4f,-.10f,j*.95f-.25f,.9f,.12f,j*.95f+.25f,0xb33a2a);   /* armour plates */
        box(1.65f,-.12f,j*1.10f-.08f,2.25f,.02f,j*1.10f+.08f,0xe8d070);
    }
    turbine(-2.35f,.28f,0.f,.30f,10,0x5a5f48,0xc2cc8a,0x121410);
}
/* Each kind's own top colours, which a rival repaints in its livery. */
static const uint32_t ship_tops[SHIPS][3]={{0xd99a5c,0xb8703c,0xc97a3c},{0xd9dde2,0xc9ced6,0xc9ced6},{0x8a9a5b,0x9aa86a,0x9aa86a}};
static uint32_t shade(uint32_t c,float k){
    int r=(int)(((c>>16)&255)*k),g=(int)(((c>>8)&255)*k),b=(int)((c&255)*k);
    return ((uint32_t)(r>255?255:r)<<16)|((uint32_t)(g>255?255:g)<<8)|(uint32_t)(b>255?255:b);
}
static e3d_mesh *ship_mesh_lod(int kind,int lod,uint32_t paint){
    mb_begin();mb_lod=lod;
    if(kind==1)lance_body();else if(kind==2)bastion_body();else scarab_body();
    mb_lod=0;
    if(paint)for(int i=0;i<mb_nt;i++){
        uint32_t c=((uint32_t)mb_tri[i].r<<16)|((uint32_t)mb_tri[i].g<<8)|mb_tri[i].b;
        for(int k=0;k<3;k++)if(c==ship_tops[kind][k]){
            uint32_t p=shade(paint,k==0?1.f:.82f);
            mb_tri[i].r=(uint8_t)(p>>16);mb_tri[i].g=(uint8_t)(p>>8);mb_tri[i].b=(uint8_t)p;break;
        }
    }
    return mb_bake(40.f);
}
static e3d_mesh *ship_mesh(int kind){return ship_mesh_lod(kind,0,0);}
/* ── Props ─────────────────────────────────────────────────────────────── */
static e3d_mesh *cube_mesh(void){mb_begin();box(-1,-1,-1,1,1,1,0xffffff);return mb_bake(20.f);}
/* A hoop facing +X, white so the object colour tints it: radius 1.3. */
static e3d_mesh *ring_mesh_n(int n,int m){
    mb_begin();const float R=1.3f,r=.13f;int b=mb_nv;
    for(int i=0;i<n;i++)for(int j=0;j<m;j++){
        float a=6.28318530718f*i/n,c=6.28318530718f*j/m,rr=R+r*cosf(c);
        vert(r*sinf(c),rr*cosf(a),rr*sinf(a));
    }
    for(int i=0;i<n;i++)for(int j=0;j<m;j++){
        int i2=(i+1)%n,j2=(j+1)%m;
        quad(b+i*m+j,b+i2*m+j,b+i2*m+j2,b+i*m+j2,j<2?0xffffff:0xc8c8c8);
    }
    return mb_bake(60.f);
}
static e3d_mesh *ring_mesh(void){return ring_mesh_n(18,5);}
/* A pine: trunk and three stacked cones, base at y = 0, about 6 high. */
static e3d_mesh *pine_mesh(void){
    mb_begin();
    column_cap(0,0,0,1.6f,.25f,.2f,5,0x5a3a22,0x3a2414,false);
    column_cap(0,0,1.0f,3.4f,1.6f,.05f,7,0x2f6b34,0x1f4a24,true);
    column_cap(0,0,2.5f,4.8f,1.25f,.05f,7,0x3a7f3c,0x24522a,false);
    column_cap(0,0,3.8f,6.0f,.85f,.02f,6,0x4c9446,0x2c5e2e,false);
    return mb_bake(35.f);
}
/* A low rock, flat shaded. */
static e3d_mesh *rock_mesh(void){return e3d_mesh_sphere(1.f,7,4,140,92,62);}
/* A buoy: red and white drum with a lamp, base at y = 0. */
static e3d_mesh *buoy_mesh(void){
    mb_begin();
    column(0,0,-.3f,.6f,.55f,.50f,8,0xd8342a,0x8a1d16);
    column(0,0,.6f,1.2f,.48f,.40f,8,0xf2efe6,0xb0aca2);
    column(0,0,1.2f,2.2f,.08f,.08f,4,0x30343a,0x30343a);
    return mb_bake(30.f);
}
/* A tunnel arch over the whole road: two walls, two slanted beams and a
 * top beam, in a dark metal; its neon strip is a second mesh drawn unlit. */
static void arch_beams(float t,float in,uint32_t c){
    float hw=7.4f-in,top=5.6f-in,sh=4.0f-in*.5f;
    float p[6][2]={{-hw,0},{-hw,sh},{-hw*.55f,top},{hw*.55f,top},{hw,sh},{hw,0}};
    for(int i=0;i<5;i++){
        float z0=p[i][0],y0=p[i][1],z1=p[i+1][0],y1=p[i+1][1];
        float dz=z1-z0,dy=y1-y0,l=sqrtf(dz*dz+dy*dy),nz=-dy/l*t,ny=dz/l*t;
        int b=mb_nv;
        for(int k=0;k<2;k++){float x=k?.22f:-.22f;
            vert(x,y0-ny,z0-nz);vert(x,y1-ny,z1-nz);vert(x,y1+ny,z1+nz);vert(x,y0+ny,z0+nz);}
        quad(b,b+1,b+2,b+3,c);quad(b+4,b+7,b+6,b+5,c);
        quad(b,b+4,b+5,b+1,c);quad(b+1,b+5,b+6,b+2,c);quad(b+2,b+6,b+7,b+3,c);quad(b+3,b+7,b+4,b,c);
    }
}
static e3d_mesh *arch_mesh(void){mb_begin();arch_beams(.34f,0,0x2a2d3a);return mb_bake(30.f);}
static e3d_mesh *arch_glow_mesh(void){mb_begin();arch_beams(.07f,.40f,0xffffff);return mb_bake(30.f);}
/* Two chevrons flat on the ground pointing +X: a boost pad. */
static e3d_mesh *pad_mesh(void){
    mb_begin();
    for(int k=0;k<2;k++){
        float x=k*1.1f;int b=mb_nv;
        vert(x-.5f,0,-1.1f);vert(x+.4f,0,0);vert(x-.5f,0,1.1f);vert(x-.05f,0,1.1f);vert(x+.85f,0,0);vert(x-.05f,0,-1.1f);
        quad(b,b+5,b+4,b+1,0xffffff);quad(b+1,b+4,b+3,b+2,0xffffff);
    }
    return mb_bake(10.f);
}
/* A bonus pod: an octahedron, white so the object colour tints it. */
static e3d_mesh *pod_mesh(void){
    mb_begin();int t=vert(0,1,0),bt=vert(0,-1,0),b=mb_nv;
    for(int j=0;j<4;j++){float a=1.5707963f*j;vert(cosf(a),0,sinf(a));}
    for(int j=0;j<4;j++){int k=(j+1)%4;tri(t,b+k,b+j,0xffffff);tri(bt,b+j,b+k,0xd0d0d0);}
    return mb_bake(10.f);
}
/* A flat disc on the ground: the ship's shadow. */
static e3d_mesh *disc_mesh(void){
    mb_begin();int c=vert(0,0,0),b=mb_nv;
    for(int j=0;j<14;j++){float a=6.28318530718f*j/14;vert(cosf(a),0,sinf(a));}
    for(int j=0;j<14;j++)tri(c,b+(j+1)%14,b+j,0xffffff);
    return mb_bake(10.f);
}
static void model(e3d_mat *out,float x,float y,float z,float sx,float sy,float sz,float yaw,float roll){
    e3d_mat r,s;e3d_move(out,x,y,z);e3d_rotate(&r,roll,yaw,0);
    e3d_scale(&s,sx,sy,sz);e3d_mul(out,&r);e3d_mul(out,&s);
}
static void object(e3d_t *e,const e3d_mesh *m,float x,float y,float z,float sx,float sy,float sz,float yaw,float roll,uint32_t flags,int32_t col){
    if(!m)return;
    e3d_object o;e3d_object_init(&o,m);model(&o.m,x,y,z,sx,sy,sz,yaw,roll);
    o.flags=E3D_NO_SHADOW|flags;o.color=col;e3d_draw(e,&o);
}
