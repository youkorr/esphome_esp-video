/* SCARAB X-9 original procedural mesh. +X nose, +Y up, +Z right.
 * Closed lofts, swept pincers and recessed turbine rings. No external assets. */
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
static void loft(builder *b,const section *s,int nr,int n,float z,uint32_t side,uint32_t top,uint32_t cap){
    int base=b->nv;
    for(int i=0;i<nr;i++)for(int j=0;j<n;j++){
        float a=6.28318530718f*j/n;
        vert(b,s[i].x,s[i].y+s[i].h*cosf(a),z+s[i].w*sinf(a));
    }
    for(int i=0;i<nr-1;i++)for(int j=0;j<n;j++){
        int a=base+i*n+j,c=base+i*n+(j+1)%n;
        uint32_t col=(j<n/4||j>=3*n/4)?top:side;
        quad(b,a,c,c+n,a+n,col);
    }
    int rear=b->nv;vert(b,s[0].x,s[0].y,z);vert(b,s[nr-1].x,s[nr-1].y,z);
    for(int j=0;j<n;j++){
        int k=(j+1)%n;
        tri(b,rear,base+k,base+j,cap);
        tri(b,rear+1,base+(nr-1)*n+j,base+(nr-1)*n+k,cap);
    }
}
/* 6-vertex convex swept fin prism; two 4-triangle caps and six quads. */
static void pincer(builder *b,int sign){
    static const float outline[6][2]={{-1.55f,.80f},{-1.80f,1.90f},{-.75f,2.38f},{1.55f,1.94f},{2.18f,1.32f},{.70f,.77f}};
    int base=b->nv;
    for(int k=0;k<2;k++)for(int j=0;j<6;j++)
        vert(b,outline[j][0],k?.08f:-.15f,sign*outline[j][1]);
    for(int j=1;j<5;j++){
        tri(b,base,base+j+1,base+j,0x293239);
        tri(b,base+6,base+6+j,base+7+j,0xba622f);
    }
    for(int j=0;j<6;j++){
        int k=(j+1)%6;quad(b,base+j,base+k,base+6+k,base+6+j,j==2?0xf9a34b:0x434a4f);
    }
}
/* Closed annular turbine lip with a hollow dark inner wall. */
static void turbine(builder *b,float z){
    const int n=12;
    const float xx[4]={-2.62f,-2.36f,-2.30f,-2.62f};
    const float rr[4]={.49f,.52f,.34f,.33f};
    const uint32_t colors[4]={0x9e542d,0xc17b45,0x272c31,0x996039};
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
    /* 5x12 hull, 3x8 canopy, 2x3x12 nacelles, 2x4x12 rings, 2 fins. */
    e3d_mesh *m=e3d_mesh_create(62+26+2*38+2*48+24,120+48+2*72+2*96+40);
    if(!m)return NULL;
    builder b={m,0,0};
    const section hull[]={{-2.30f,-.04f,.25f,.42f},{-1.52f,.01f,.55f,.99f},{-.10f,.05f,.56f,1.02f},{1.25f,-.04f,.32f,.63f},{2.65f,-.12f,.10f,.13f}};
    const section glass[]={{-.96f,.47f,.08f,.37f},{.12f,.50f,.28f,.47f},{1.52f,.22f,.06f,.23f}};
    const section pod[]={{-2.38f,-.08f,.49f,.49f},{-1.55f,-.08f,.48f,.49f},{.57f,-.04f,.26f,.27f}};
    loft(&b,hull,5,12,0,0x41494f,0xb36a39,0x353c42);
    loft(&b,glass,3,8,0,0x5c301a,0xe9a64a,0x51371e);
    for(int j=-1;j<=1;j+=2){
        loft(&b,pod,3,12,j*1.35f,0x454b50,0x92603e,0x22292c);
        pincer(&b,j);
        turbine(&b,j*1.35f);
    }
    if(b.nv!=m->nverts||b.nt!=m->ntris){e3d_mesh_free(m);return NULL;}
    e3d_mesh_finish(m,52.f);return m;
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
