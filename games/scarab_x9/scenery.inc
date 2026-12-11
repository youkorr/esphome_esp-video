/* SPDX-License-Identifier: MIT
 * Copyright (c) 2024-2026 youkorr
 * Part of Portall: https://github.com/youkorr/esphome_esp-video
 *
 * SCARAB X-9 scenery: everything behind the 3D, painted one row at a time
 * by E3D's background callback. Nothing here is a picture or an asset.
 *
 * Four themes share one painter: a sky (gradient, stars, cloud bands, a sun
 * or a moon and its glow), two ridges on the horizon that turn with the
 * circuit's heading (the tables wrap once round the compass), and a ground
 * that is the plane under E3D's own camera -- so the road painted on it is
 * exactly where the 3D objects beside it stand, round every bend.
 *
 * Detail is chosen by how much world a pixel covers: far rows get none
 * (they would only shimmer) and fade to the haze, which is also the fog
 * colour of the 3D. Colours are made once per row; a pixel is a lookup. */
#define CAM_Y 1.25f
#define CAM_PITCH (-9.f)
#define GROUND_Y (-1.65f)
#define SEAM 12.f
#define RP_MAX 1600                    /* ridge tables: one turn of the compass, in pixels */
typedef struct{int r,g,b;} rgbf;
enum {SUN_NONE,SUN_BARS,SUN_DISC,SUN_MOON};
enum {FAR_NONE,FAR_HILLS,FAR_ISLANDS};
enum {NEAR_NONE,NEAR_MESAS,NEAR_PINES,NEAR_CITY};
enum {GROUND_SAND,GROUND_GRASS,GROUND_WATER,GROUND_GRID};
enum {ROAD_ASPHALT,ROAD_BRIDGE,ROAD_NEON};
typedef struct{
    rgbf sky[5];rgbf haze;float fog;
    int sun;float sun_alt,sun_r,sun_az;rgbf sun_top,sun_bot,glow;float glow_k;
    int clouds;rgbf cloud_lo,cloud_hi;int stars;
    int far,near;rgbf far_col,near_col,rim_far,rim_near,lights;
    int ground,road;
    rgbf light;float ambient;
} theme_def;
static const theme_def themes[THEMES]={
    [TH_DESERT]={{{10,8,34},{52,24,76},{148,56,78},{224,114,78},{236,150,104}},{236,150,104},.013f,
        SUN_BARS,.75f,.11f,.35f,{255,236,140},{255,104,86},{255,196,126},.6f,
        3,{126,64,112},{255,150,118},1,
        FAR_HILLS,NEAR_MESAS,{120,74,118},{40,24,42},{214,132,130},{214,112,62},{255,190,90},
        GROUND_SAND,ROAD_ASPHALT,{255,228,195},.58f},
    [TH_FOREST]={{{70,130,200},{104,160,214},{150,192,222},{196,218,220},{214,226,214}},{206,220,206},.011f,
        SUN_DISC,2.2f,.075f,-.5f,{255,252,226},{255,240,190},{255,250,220},.45f,
        3,{214,226,236},{252,252,250},0,
        FAR_HILLS,NEAR_PINES,{120,150,170},{30,62,40},{170,196,206},{70,110,66},{255,255,255},
        GROUND_GRASS,ROAD_ASPHALT,{255,250,236},.62f},
    [TH_OCEAN]={{{36,90,170},{70,130,200},{120,170,214},{186,206,214},{226,214,190}},{222,212,192},.010f,
        SUN_DISC,.9f,.10f,.6f,{255,246,200},{255,200,130},{255,226,170},.7f,
        3,{200,214,230},{255,255,255},0,
        FAR_ISLANDS,NEAR_NONE,{86,120,130},{40,60,64},{150,180,170},{100,120,110},{255,240,180},
        GROUND_WATER,ROAD_BRIDGE,{255,244,224},.62f},
    [TH_TUNNEL]={{{4,4,14},{12,8,34},{30,12,58},{60,20,82},{86,30,96}},{70,24,86},.018f,
        SUN_MOON,1.6f,.06f,.2f,{230,236,255},{190,200,240},{150,140,220},.35f,
        0,{0,0,0},{0,0,0},2,
        FAR_NONE,NEAR_CITY,{0,0,0},{16,10,30},{0,0,0},{80,40,120},{255,214,120},
        GROUND_GRID,ROAD_NEON,{200,170,255},.50f},
};
typedef struct{
    const theme_def *th;int theme;
    int horizon,rp;
    uint16_t sky[H];uint8_t cloud[H];uint16_t cloud_col[H];
    int16_t star_x[H];uint8_t star_b[H];
    float wpp[H],fwd[H],step[H];uint8_t haze[H];
    uint16_t far_col[H],near_col[H];
    uint8_t far_h[RP_MAX],near_h[RP_MAX],mark[RP_MAX];
    uint8_t noise[256],wave[256],glow[256];
    int sun_y,sun_r,glow_r,max_ridge;
} landscape;
/* A pool of light on the ground, in the camera's world: forward fx,
 * across fz, its half-lengths, colour and strength (0..256). */
typedef struct{float fx,fz,rx,rz;uint16_t col;int str;} light_pool;
#define MAX_POOLS 24
typedef struct{
    const landscape *bg;const bend *bd;float scam,camz;unsigned frame;
    light_pool pool[MAX_POOLS];int npool;
    uint32_t sky_key;               /* what the sky depends on this frame */
} background_ctx;
/* The sky changes only when the heading, the slide or its slow animation
 * does: each row is kept with the key it was painted for, and copied while
 * the key holds. Written by the row's own thread only. */
static uint16_t *g_sky_cache;static uint32_t g_sky_row_key[H];
static uint16_t mix565(uint16_t a,uint16_t b,int t){
    int ra=a>>11,ga=(a>>5)&63,ba=a&31,rb=b>>11,gb=(b>>5)&63,bb=b&31;
    return (uint16_t)(((ra+(((rb-ra)*t)>>8))<<11)|((ga+(((gb-ga)*t)>>8))<<5)|(ba+(((bb-ba)*t)>>8)));
}
static rgbf lerp3(rgbf a,rgbf b,float t){return (rgbf){(int)(a.r+(b.r-a.r)*t),(int)(a.g+(b.g-a.g)*t),(int)(a.b+(b.b-a.b)*t)};}
static int clamp255(int v){return v<0?0:v>255?255:v;}
static uint16_t c565(rgbf c){return rgb(clamp255(c.r),clamp255(c.g),clamp255(c.b));}
static uint32_t c888(rgbf c){return ((uint32_t)clamp255(c.r)<<16)|((uint32_t)clamp255(c.g)<<8)|(uint32_t)clamp255(c.b);}
static uint32_t hash32(uint32_t x){x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;x^=x>>16;return x;}
static void landscape_init(landscape *b,int theme){
    memset(b,0,sizeof *b);
    const theme_def *T=&themes[theme];b->th=T;b->theme=theme;
    b->rp=(int)(6.28318530718f*F);if(b->rp>RP_MAX)b->rp=RP_MAX;
    const float pd=-CAM_PITCH*0.0174532925f,c=cosf(pd),s=sinf(pd),dy=GROUND_Y-CAM_Y;
    b->horizon=H;
    for(int y=0;y<H;y++){
        float k=((float)H*.5f-(y+.5f))/F,den=k*c-s;
        if(den<-1e-4f){
            if(b->horizon==H)b->horizon=y;
            float t=dy*(c+k*s)/den,depth=c*t-s*dy;
            b->fwd[y]=t;b->wpp[y]=depth/F;
            b->haze[y]=(uint8_t)((1.f-expf(-t*T->fog))*255.f);
        }
    }
    for(int y=b->horizon;y<H;y++)b->step[y]=y+1<H?b->fwd[y]-b->fwd[y+1]:0.f;
    const int hz=b->horizon;
    static const float at[5]={0.f,.45f,.74f,.92f,1.f};
    for(int y=0;y<hz;y++){
        float f=(float)y/(float)(hz>1?hz-1:1);int i=0;while(i<3&&f>at[i+1])i++;
        b->sky[y]=c565(lerp3(T->sky[i],T->sky[i+1],(f-at[i])/(at[i+1]-at[i])));
    }
    for(int i=0;i<256;i++){
        float a=6.28318530718f*i/256.f,w=.5f+.5f*sinf(a)*.6f+.5f*sinf(3.f*a+1.3f)*.4f;
        b->wave[i]=(uint8_t)(255.f*fmaxf(0.f,fminf(1.f,w*w)));
        b->noise[i]=(uint8_t)(hash32((uint32_t)i*2654435761u+7u)>>24);
        float g=1.f-i/255.f;b->glow[i]=(uint8_t)(255.f*g*g);
    }
    for(int y=0;y<hz;y++){
        b->star_x[y]=-1;
        float lim=T->stars==2?.85f:.5f;
        if(T->stars&&y<hz*lim&&(hash32(y*911u+3u)&3u)!=0){
            b->star_x[y]=(int16_t)(hash32(y*31u+17u)%(unsigned)b->rp);
            b->star_b[y]=(uint8_t)(110+hash32(y*7u+5u)%146u);
        }
    }
    static const float band[3][2]={{.30f,.05f},{.52f,.04f},{.74f,.035f}};
    for(int k=0;k<T->clouds&&k<3;k++){
        float mid=band[k][0]*hz,half=band[k][1]*hz*(theme==TH_DESERT?1.f:1.6f)+1.f;
        for(int y=(int)(mid-half);y<=(int)(mid+half);y++){
            if(y<0||y>=hz)continue;
            float t=1.f-fabsf(y-mid)/half;
            b->cloud[y]=(uint8_t)(235.f*sqrtf(t));
            b->cloud_col[y]=c565(lerp3(T->cloud_hi,T->cloud_lo,fminf(1.f,(y-mid+half)/(2.f*half))*.5f+(theme==TH_DESERT?band[k][0]*.0f:0.f)));
            if(theme==TH_DESERT)b->cloud_col[y]=c565(lerp3(T->cloud_lo,T->cloud_hi,band[k][0]*.9f+(y>mid?.1f:0.f)));
        }
    }
    b->sun_r=(int)(H*T->sun_r);
    b->sun_y=hz-(int)(b->sun_r*T->sun_alt)-(T->sun==SUN_BARS?0:(int)(hz*.12f));
    if(T->sun==SUN_DISC&&theme==TH_FOREST)b->sun_y=(int)(hz*.30f);
    b->glow_r=b->sun_r*(T->sun==SUN_MOON?3:4);
    /* ridges, periodic over one turn of the compass */
    const int rp=b->rp;float sc=H/240.f;
    for(int i=0;i<rp;i++){
        float a=6.28318530718f*i/rp;float h=0;
        if(T->far==FAR_HILLS)h=11.f+7.f*sinf(a*7.f+1.f)+5.f*sinf(a*19.f+2.3f)+2.5f*sinf(a*47.f+.4f);
        else if(T->far==FAR_ISLANDS){
            for(int k=0;k<6;k++){
                float c0=6.28318530718f*(hash32(k*41u+9u)%1000u)/1000.f,wd=.05f+.04f*(hash32(k*13u)%100u)/100.f;
                float d=a-c0;while(d>3.14159f)d-=6.28318530718f;while(d<-3.14159f)d+=6.28318530718f;
                float g=expf(-(d*d)/(wd*wd));h=fmaxf(h,(5.f+9.f*(hash32(k*7u+1u)%100u)/100.f)*g);
            }
            if(h<1.2f)h=0;
        }
        b->far_h[i]=(uint8_t)fmaxf(0.f,h*sc);
    }
    if(T->near==NEAR_MESAS){
        int i=0;uint32_t r=12345u;float level=6.f;
        while(i<rp){
            r=hash32(r+1u);int width=18+(int)(r%56u);r=hash32(r+1u);float next=3.f+(float)(r%15u);
            for(int j=0;j<width&&i<rp;j++,i++){float t=j<5?j/5.f:1.f;b->near_h[i]=(uint8_t)fmaxf(1.f,(level+(next-level)*t)*sc);}
            level=next;
        }
        for(int k=0;k<12;k++){
            int p=(int)(hash32(k*97u+11u)%(unsigned)(rp-2));int tall=(int)((14+hash32(k*13u+5u)%16u)*sc);
            for(int j=0;j<2;j++){int h=b->near_h[p+j]+tall;b->near_h[p+j]=(uint8_t)(h>250?250:h);b->mark[p+j]=1;}
        }
    }else if(T->near==NEAR_PINES){
        for(int i=0;i<rp;i++){
            float a=6.28318530718f*i/rp,base=5.f+3.f*sinf(a*5.f+.7f)+2.f*sinf(a*13.f);
            int tw=7,ti=i/tw;float lx=(float)(i%tw)-3.f;
            float th=6.f+(float)(hash32((uint32_t)ti*77u+3u)%9u);
            float tree=th*(1.f-fabsf(lx)/3.5f);
            b->near_h[i]=(uint8_t)fmaxf(1.f,(base+fmaxf(0.f,tree))*sc);
        }
    }else if(T->near==NEAR_CITY){
        int i=0;uint32_t r=777u;
        while(i<rp){
            r=hash32(r+3u);int wd=8+(int)(r%14u);r=hash32(r+3u);int ht=(int)((8+r%34u)*sc);
            if(hash32(r)%5u==0)ht=(int)((40+r%14u)*sc);
            for(int j=0;j<wd&&i<rp;j++,i++){b->near_h[i]=(uint8_t)(j==0||j==wd-1?ht*0+ (ht>4?ht-2:ht):ht);b->mark[i]=(uint8_t)(j==0?2:0);}
        }
    }
    b->max_ridge=0;
    for(int k=0;k<rp;k++){if(b->far_h[k]>b->max_ridge)b->max_ridge=b->far_h[k];if(b->near_h[k]>b->max_ridge)b->max_ridge=b->near_h[k];}
    for(int y=0;y<hz;y++){
        float f=(float)(hz-y)/(float)(b->max_ridge+1);
        b->far_col[y]=c565(lerp3(T->haze,T->far_col,fminf(1.f,f*1.6f+.3f)));
        b->near_col[y]=c565(lerp3(lerp3(T->near_col,T->haze,.35f),T->near_col,fminf(1.f,f*2.f)));
    }
}
static int wrapi(int v,int m){v%=m;return v<0?v+m:v;}
static void sky_row_paint(uint16_t *row,int y,int w,const background_ctx *c);
static void sky_row(uint16_t *row,int y,int w,const background_ctx *c){
    if(g_sky_cache&&w==W){
        uint16_t *keep=g_sky_cache+(size_t)y*W;
        if(g_sky_row_key[y]==c->sky_key){memcpy(row,keep,W*2);return;}
        sky_row_paint(row,y,w,c);memcpy(keep,row,W*2);g_sky_row_key[y]=c->sky_key;return;
    }
    sky_row_paint(row,y,w,c);
}
static void sky_row_paint(uint16_t *row,int y,int w,const background_ctx *c){
    const landscape *b=c->bg;const theme_def *T=b->th;uint16_t base=b->sky[y];
    int turn=(int)lrintf(c->bd->head_abs*F);                 /* the compass, in pixels */
    for(int x=0;x<w;x++)row[x]=base;
    if(b->cloud[y]){
        int drift=(int)(c->frame/6u)+y*37+turn*2;   /* frame/6: the cache key moves with it */
        for(int x=0;x<w;x++){
            int a=(b->cloud[y]*b->wave[(x*2+drift)&255])>>8;
            if(a>6)row[x]=mix565(row[x],b->cloud_col[y],a);
        }
    }
    if(T->sun!=SUN_NONE){
        int sx=w/2+wrapi((int)lrintf(T->sun_az*F)-turn+b->rp/2,b->rp)-b->rp/2;
        int dyg=abs(y-b->sun_y);
        if(dyg<b->glow_r&&sx>-b->glow_r&&sx<w+b->glow_r){
            float g=1.f-(float)dyg/b->glow_r;int gr=(int)(T->glow_k*255.f*g*g);
            int x0=sx-b->glow_r,x1=sx+b->glow_r;if(x0<0)x0=0;if(x1>w)x1=w;
            uint16_t gc=c565(T->glow);
            for(int x=x0;x<x1;x++){int a=(gr*b->glow[abs(x-sx)*255/b->glow_r])>>8;row[x]=mix565(row[x],gc,a);}
        }
        int dy=y-b->sun_y;
        if(abs(dy)<b->sun_r){
            int cut=0;
            if(T->sun==SUN_BARS){int d0=dy+b->sun_r/2;if(d0>0){int per=5,gap=1+d0*3/b->sun_r;cut=(d0%per)<gap;}}
            if(!cut){
                int half=(int)sqrtf((float)(b->sun_r*b->sun_r-dy*dy));
                uint16_t col=c565(lerp3(T->sun_top,T->sun_bot,(float)(dy+b->sun_r)/(2.f*b->sun_r)));
                for(int x=sx-half;x<=sx+half;x++)if(x>=0&&x<w){
                    if(T->sun==SUN_MOON&&((hash32((uint32_t)(x-sx+64)*131u+(uint32_t)(dy+64))&15u)==0))row[x]=mix565(col,0x0000,60);
                    else row[x]=col;
                }
            }
        }
    }
    if(b->star_x[y]>=0){
        int x=wrapi(b->star_x[y]-turn,b->rp);
        if(x<w){
            int tw=b->wave[((c->frame/6u)*18u+(unsigned)b->star_x[y]*7u)&255];
            int a=(b->star_b[y]*(96+tw*5/8))>>8;
            row[x]=mix565(row[x],0xffff,a);
        }
    }
    int up=b->horizon-y;
    if(up<=b->max_ridge){
        int sf=turn+(int)(-c->camz*1.5f),sn=turn+(int)(-c->camz*4.f);
        uint16_t rim_far=c565(T->rim_far),rim_near=c565(T->rim_near),lit=c565(T->lights);
        unsigned blink=(c->frame/24u)&1u;
        int fi=wrapi(sf,b->rp)-1,ni=wrapi(sn,b->rp)-1;
        for(int x=0;x<w;x++){
            if(++fi>=b->rp)fi=0;
            if(++ni>=b->rp)ni=0;
            int hn=b->near_h[ni],hf=b->far_h[fi];
            if(up<=hn){
                if(T->near==NEAR_CITY){
                    uint32_t hsh=hash32((uint32_t)(ni/3)*97u+(uint32_t)(up/4)*13u);
                    if(up==hn)row[x]=rim_near;
                    else if((ni%3)!=0&&(up%4)!=0&&(hsh&3u)==0)row[x]=(hsh&16u)?lit:rgb(90,220,255);
                    else row[x]=b->near_col[y];
                }else if(b->mark[ni]&&up==hn)row[x]=blink?lit:rgb(150,70,40);
                else row[x]=up==hn?rim_near:b->near_col[y];
            }else if(hf&&up<=hf)row[x]=up==hf?rim_far:b->far_col[y];
        }
    }
}
static void ground_span(uint16_t *row,int x0,int x1,const uint16_t *pal,int32_t z12,int32_t dz12,int shift,uint32_t key,const uint8_t *noise,uint16_t stone,int stone_th){
    if(x0<0){z12-=x0*dz12;x0=0;}
    for(int x=x0;x<x1;x++,z12+=dz12){
        uint32_t cell=(uint32_t)(z12>>shift)+key;
        row[x]=pal[noise[cell&255u]>>5];
        if(stone&&noise[(cell*7u+13u)&255u]>stone_th)row[x]=stone;
    }
}
static int clampx(float v,int w){if(v<-1.f)return -1;if(v>w+1.f)return w+1;return (int)lrintf(v);}
static void ground_row(uint16_t *row,int y,int w,const background_ctx *c){
    const landscape *b=c->bg;const theme_def *T=b->th;const bend *bd=c->bd;
    float wpp=b->wpp[y],inv=1.f/wpp,t=b->fwd[y],fx=t+c->scam;
    int hz=b->haze[y];uint16_t haze=c565(T->haze);
    bool mid=wpp<.30f;
    float lat,half;
    if(t<bd->far_x){int i=(int)t;float u=t-i;lat=bd->lat_at[i]+(bd->lat_at[i+1]-bd->lat_at[i])*u;half=bd->half_at[i];}
    else{lat=bd->far_lat+bd->far_slope*(t-bd->far_x);half=bd->far_half;}
    float cx=w*.5f+(lat-c->camz)*inv;
    int32_t dz12=(int32_t)(wpp*4096.f);
    int32_t zrel=(int32_t)((c->camz-lat-(w*.5f)*wpp)*4096.f);   /* across the road, from its centre */
    uint32_t keyf=hash32((uint32_t)(int32_t)floorf(fx*2.f)),keyr=hash32((uint32_t)(int32_t)floorf(fx*4.f)+99u);
    bool seam=floorf(fx/SEAM)!=floorf((fx-b->step[y])/SEAM);
    #define ZX(z) clampx(cx+(z)*inv,w)
    /* the off-road surface, all across first */
    uint16_t pal[8],stone=0;int stone_th=249;
    if(T->ground==GROUND_SAND){
        int dune=b->wave[(int)(fx*22.f)&255]>>6;
        static const rgbf sb[4]={{146,92,60},{154,98,64},{162,104,68},{172,112,73}};
        for(int i=0;i<8;i++){int k=(mid?i/2:2)+dune-1;k=k<0?0:k>3?3:k;pal[i]=mix565(c565(sb[k]),haze,hz);}
        if(wpp<.09f)stone=mix565(rgb(86,56,46),haze,hz);
        ground_span(row,0,w,pal,zrel,dz12,11,keyf,b->noise,stone,stone_th);
    }else if(T->ground==GROUND_GRASS){
        int band=((int)floorf(fx/4.f))&1;
        static const rgbf gb[4]={{58,112,48},{66,124,52},{74,134,58},{84,146,64}};
        for(int i=0;i<8;i++){int k=(mid?i/2:2)-band;k=k<0?0:k>3?3:k;pal[i]=mix565(c565(gb[k]),haze,hz);}
        if(wpp<.09f){stone=mix565((hash32((uint32_t)(int32_t)fx)&1u)?rgb(240,230,120):rgb(236,236,240),haze,hz);stone_th=251;}
        ground_span(row,0,w,pal,zrel,dz12,11,keyf,b->noise,stone,stone_th);
    }else if(T->ground==GROUND_WATER){
        int wv=b->wave[((int)(fx*18.f)+(int)c->frame*3)&255]>>6;
        static const rgbf wb[4]={{22,70,120},{30,84,138},{40,100,154},{56,120,170}};
        for(int i=0;i<8;i++){int k=(mid?(i*3)/8:1)+wv-1;k=k<0?0:k>3?3:k;pal[i]=mix565(c565(wb[k]),haze,hz);}
        uint32_t key=keyf+c->frame/5u;
        ground_span(row,0,w,pal,zrel,dz12,10,key,b->noise,0,255);
        /* the sun's path on the water: glints in a cone towards it */
        int sx=w/2+wrapi((int)lrintf(T->sun_az*F)-(int)lrintf(bd->head_abs*F)+b->rp/2,b->rp)-b->rp/2;
        int spread=6+(y-b->horizon)*2;
        uint16_t glint=mix565(rgb(255,246,214),haze,hz/3);
        for(int x=sx-spread;x<sx+spread;x++)if(x>=0&&x<w){
            uint8_t nv=b->noise[(uint32_t)(x*7+y*13+(int)(c->frame/3u))&255u];
            if(nv>(170+abs(x-sx)*80/spread))row[x]=glint;
        }
    }else{
        uint16_t bgc=mix565(rgb(10,6,22),haze,hz),line=mix565(rgb(220,60,200),haze,hz/2);
        for(int x=0;x<w;x++)row[x]=bgc;
        if(seam||floorf(fx/4.f)!=floorf((fx-b->step[y])/4.f))for(int x=0;x<w;x++)row[x]=line;
        else if(mid){
            int32_t z=zrel;
            int32_t lw=dz12>328?dz12:328;
            for(int x=0;x<w;x++,z+=dz12)if(((z%8192)+8192)%8192<lw)row[x]=line;
        }
    }
    /* the road */
    const float hw=half;
    int xs[6]={ZX(-hw),ZX(-hw+.25f),ZX(-hw+.85f),ZX(hw-.85f),ZX(hw-.25f),ZX(hw)};
    for(int i=0;i<6;i++){if(xs[i]<0)xs[i]=0;if(xs[i]>w)xs[i]=w;}
    uint16_t road[8],edge,kerb;
    if(T->road==ROAD_ASPHALT){
        static const rgbf rb[4]={{38,36,45},{41,39,48},{44,42,51},{47,45,54}};
        for(int i=0;i<8;i++)road[i]=mix565(seam?rgb(22,21,27):c565(rb[mid?(i*3)/8:1]),haze,hz);
        edge=mix565(T->ground==GROUND_GRASS?rgb(250,250,240):rgb(255,164,64),haze,hz/2);
        kerb=mix565(((int)floorf(fx/1.5f))&1?rgb(196,52,40):rgb(214,204,190),haze,hz);
    }else if(T->road==ROAD_BRIDGE){
        static const rgbf rb[4]={{112,110,106},{120,118,112},{128,126,120},{136,134,128}};
        for(int i=0;i<8;i++)road[i]=mix565(seam?rgb(80,78,76):c565(rb[mid?(i*3)/8:1]),haze,hz);
        edge=mix565(rgb(236,236,230),haze,hz);
        kerb=mix565(((int)floorf(fx/3.f))&1?rgb(70,74,80):rgb(150,154,160),haze,hz);
    }else{
        static const rgbf rb[4]={{12,10,26},{15,12,30},{18,14,34},{22,16,40}};
        for(int i=0;i<8;i++)road[i]=mix565(seam?rgb(60,20,90):c565(rb[mid?(i*3)/8:1]),haze,hz);
        edge=mix565(rgb(70,230,255),haze,hz/3);
        kerb=mix565(((int)floorf(fx/2.f))&1?rgb(30,90,140):rgb(14,24,46),haze,hz);
    }
    for(int x=xs[0];x<xs[1];x++)row[x]=edge;
    for(int x=xs[4];x<xs[5];x++)row[x]=edge;
    uint16_t k2=mid?kerb:mix565(kerb,road[2],128);
    for(int x=xs[1];x<xs[2];x++)row[x]=k2;
    for(int x=xs[3];x<xs[4];x++)row[x]=k2;
    ground_span(row,xs[2],xs[3],road,zrel+xs[2]*dz12,dz12,10,keyr,b->noise,0,255);
    if(mid&&!seam){
        if(T->road==ROAD_BRIDGE){
            uint16_t yel=mix565(rgb(240,200,40),haze,hz);
            for(int s=-1;s<=1;s+=2){int a=ZX(s*.18f-.06f),e=ZX(s*.18f+.06f);if(e<=a)e=a+1;
                for(int x=a;x<e;x++)if(x>=xs[2]&&x<xs[3])row[x]=yel;}
        }else if(fmodf(fx,5.f)<2.5f){
            uint16_t lane=T->road==ROAD_NEON?mix565(rgb(255,80,200),haze,hz/2):mix565(rgb(190,178,150),haze,hz);
            for(int s=-1;s<=1;s+=2){int a=ZX(s*2.6f-.07f),e=ZX(s*2.6f+.07f);if(e<=a)e=a+1;
                for(int x=a;x<e;x++)if(x>=xs[2]&&x<xs[3])row[x]=lane;}
        }
    }
    #undef ZX
    /* pools of light: lamps, neon, engines and headlights, added on top */
    if(c->npool){
        int fade=256-hz;
        for(int i=0;i<c->npool;i++){
            const light_pool *p=&c->pool[i];
            float dt=t-p->fx;if(dt<-p->rx||dt>p->rx)continue;
            float f=1.f-(dt*dt)/(p->rx*p->rx);
            float rz=p->rz*sqrtf(f);
            int a0=(int)((float)p->str*f*fade/256.f);if(a0<4)continue;
            float xc=w*.5f+(p->fz-c->camz)*inv,hwp=rz*inv;
            int x0=(int)(xc-hwp),x1=(int)(xc+hwp)+1;if(x0<0)x0=0;if(x1>w)x1=w;
            if(x1<=x0)continue;
            float ih=1.f/fmaxf(hwp,.5f);
            int pr=p->col>>11,pg=(p->col>>5)&63,pb=p->col&31;
            for(int x=x0;x<x1;x++){
                float u=(x-xc)*ih;float k=1.f-u*u;if(k<=0)continue;
                int a=(int)(a0*k);
                uint16_t v=row[x];
                int r=(v>>11)+((pr*a)>>8),g=((v>>5)&63)+((pg*a)>>8),bb=(v&31)+((pb*a)>>8);
                row[x]=(uint16_t)(((r>31?31:r)<<11)|((g>63?63:g)<<5)|(bb>31?31:bb));
            }
        }
    }
}
static void background(uint16_t *row,int y,int w,void *arg){
    const background_ctx *c=arg;
    if(y<c->bg->horizon)sky_row(row,y,w,c);else ground_row(row,y,w,c);
}
