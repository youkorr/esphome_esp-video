/* SCARAB X-9 original procedural mesh. +X nose, +Y up, +Z right.
 * Closed lofts, swept pincers and recessed turbine rings. No external assets. */
#define SMOOTHED(n,sub) (((n)-1)*(sub)+1)
#define HULL_N 14
#define GLASS_N 10
#define POD_N 12
#define TURB_N 12
#define SUB 2
#define LOFT_V(ns,n) ((ns)*(n)+2)
#define LOFT_T(ns,n) (((ns)-1)*(n)*2+2*(n))
#define SHIP_V (LOFT_V(SMOOTHED(5,SUB),HULL_N)+LOFT_V(SMOOTHED(3,SUB),GLASS_N)+2*(LOFT_V(SMOOTHED(3,SUB),POD_N)+12+4*TURB_N))
#define SHIP_T (LOFT_T(SMOOTHED(5,SUB),HULL_N)+LOFT_T(SMOOTHED(3,SUB),GLASS_N)+2*(LOFT_T(SMOOTHED(3,SUB),POD_N)+20+8*TURB_N))
typedef struct {e3d_mesh *m; int nv,nt;} builder;
typedef struct {float x,y,h,w;} section;
static void vert(builder *b,float x,float y,float z){
    float *p=b->m->pos[b->nv++];p[0]=x;p[1]=y;p[2]=z;
}
static void tri(builder *b,int a,int c,int d,uint32_t col){
    e3d_tri *t=&b->m->tris[b->nt++];
    t->v[0]=a;t->v[1]=c;t->v[2]=d;t->r=(uint8_t)(col>>16);t->g=(uint8_t)(col>>8);t->b=(uint8_t)col;
}
static void quad(builder *b,int a,int c,int d,int f,uint32_t col){
    tri(b,a,c,d,col);tri(b,a,d,f,col);
}
/* A closed loft through sections, with three colours: top, flanks and
 * belly, so the light reads the shape. */
static void loft(builder *b,const section *s,int nr,int n,float z,uint32_t side,uint32_t top,uint32_t cap,uint32_t belly){
    int base=b->nv;
    for(int i=0;i<nr;i++)for(int j=0;j<n;j++){
        float a=6.28318530718f*j/n;
        vert(b,s[i].x,s[i].y+s[i].h*cosf(a),z+s[i].w*sinf(a));
    }
    for(int i=0;i<nr-1;i++)for(int j=0;j<n;j++){
        int a=base+i*n+j,c=base+i*n+(j+1)%n;
        float mid=(j+.5f)/n;
        uint32_t col=(mid<.22f||mid>.78f)?top:(mid>.38f&&mid<.62f)?belly:side;
        quad(b,a,c,c+n,a+n,col);
    }
    int rear=b->nv;vert(b,s[0].x,s[0].y,z);vert(b,s[nr-1].x,s[nr-1].y,z);
    for(int j=0;j<n;j++){
        int k=(j+1)%n;
        tri(b,rear,base+k,base+j,cap);
        tri(b,rear+1,base+(nr-1)*n+j,base+(nr-1)*n+k,cap);
    }
}
/* Catmull-Rom through a few hand-placed sections: sub-1 new sections
 * between each pair, the hand-placed ones kept exactly, so a hull drawn
 * with five sections curves instead of bending at each of them. */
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
/* 6-vertex convex swept fin prism; two 4-triangle caps and six quads. */
static void pincer(builder *b,int sign){
    static const float outline[6][2]={{-1.55f,.80f},{-1.80f,1.90f},{-.75f,2.38f},{1.55f,1.94f},{2.18f,1.32f},{.70f,.77f}};
    int base=b->nv;
    for(int k=0;k<2;k++)for(int j=0;j<6;j++)
        vert(b,outline[j][0],k?.08f:-.15f,sign*outline[j][1]);
    for(int j=1;j<5;j++){
        tri(b,base,base+j+1,base+j,0x1d2227);
        tri(b,base+6,base+6+j,base+7+j,0xc97a3c);
    }
    for(int j=0;j<6;j++){
        int k=(j+1)%6;quad(b,base+j,base+k,base+6+k,base+6+j,j==2||j==3?0xffb35a:0x3a4147);
    }
}
/* Closed annular turbine lip with a hollow dark inner wall. */
static void turbine(builder *b,float z){
    const int n=TURB_N;
    const float xx[4]={-2.62f,-2.36f,-2.30f,-2.62f};
    const float rr[4]={.49f,.52f,.34f,.33f};
    const uint32_t colors[4]={0x8a4a28,0xd98d4e,0x15181c,0x7c4b2e};
    int base=b->nv;
    for(int i=0;i<4;i++)for(int j=0;j<n;j++){
        float a=6.28318530718f*j/n;
        vert(b,xx[i],-.08f+rr[i]*cosf(a),z+rr[i]*sinf(a));
    }
    for(int i=0;i<4;i++)for(int j=0;j<n;j++){
        int k=(j+1)%n,m=(i+1)%4;
        quad(b,base+i*n+j,base+i*n+k,base+m*n+k,base+m*n+j,colors[i]);
    }
}
static e3d_mesh *ship_mesh(void){
    /* Hull, canopy and two pods are lofts through Catmull-Rom sections;
     * then two pincers and two turbine rings. Ivory-copper top, gunmetal
     * flanks, a dark belly, tinted glass: four materials the light can tell
     * apart, where one copper everywhere read as a single blob. */
    e3d_mesh *m=e3d_mesh_create(SHIP_V,SHIP_T);
    if(!m)return NULL;
    builder b={m,0,0};
    const section hull[]={{-2.30f,-.04f,.25f,.42f},{-1.52f,.01f,.55f,.99f},{-.10f,.06f,.56f,1.02f},{1.25f,-.03f,.32f,.63f},{2.75f,-.12f,.07f,.10f}};
    const section glass[]={{-.96f,.47f,.08f,.37f},{.12f,.52f,.30f,.47f},{1.52f,.22f,.06f,.23f}};
    const section pod[]={{-2.38f,-.08f,.49f,.49f},{-1.55f,-.08f,.48f,.49f},{.57f,-.04f,.20f,.21f}};
    section sm[SMOOTHED(5,SUB)];
    int n=smooth(hull,5,SUB,sm);
    loft(&b,sm,n,HULL_N,0,0x353b42,0xd99a5c,0x2a3035,0x1b1f23);
    n=smooth(glass,3,SUB,sm);
    loft(&b,sm,n,GLASS_N,0,0x123038,0x6fb9c4,0x0e2228,0x0e2228);
    n=smooth(pod,3,SUB,sm);
    for(int j=-1;j<=1;j+=2){
        loft(&b,sm,n,POD_N,j*1.35f,0x3c434a,0xb8703c,0x1c2125,0x1c2125);
        pincer(&b,j);
        turbine(&b,j*1.35f);
    }
    if(b.nv!=m->nverts||b.nt!=m->ntris){e3d_mesh_free(m);return NULL;}
    e3d_mesh_finish(m,40.f);return m;
}
static e3d_mesh *cube_mesh(void){
    e3d_mesh *m=e3d_mesh_create(8,12);if(!m)return NULL;
    builder b={m,0,0};
    for(int i=0;i<8;i++)vert(&b,(i&1)?1:-1,(i&2)?1:-1,(i&4)?1:-1);
    quad(&b,0,2,6,4,0xffffff);quad(&b,1,5,7,3,0xffffff);
    quad(&b,0,4,5,1,0xffffff);quad(&b,2,3,7,6,0xffffff);
    quad(&b,0,1,3,2,0xffffff);quad(&b,4,6,7,5,0xffffff);
    e3d_mesh_finish(m,20.f);return m;
}
static void model(e3d_mat *out,float x,float y,float z,float sx,float sy,float sz,float roll){
    e3d_mat r,s;e3d_move(out,x,y,z);e3d_rotate(&r,roll,0,0);
    e3d_scale(&s,sx,sy,sz);e3d_mul(out,&r);e3d_mul(out,&s);
}
static void object(e3d_t *e,const e3d_mesh *m,float x,float y,float z,float sx,float sy,float sz,float roll,uint32_t flags,int32_t col){
    e3d_object o;e3d_object_init(&o,m);model(&o.m,x,y,z,sx,sy,sz,roll);
    o.flags=E3D_NO_SHADOW|flags;o.color=col;e3d_draw(e,&o);
}
