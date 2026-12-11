/* SPDX-License-Identifier: MIT
 * Copyright (c) 2024-2026 youkorr
 * Part of Portall: https://github.com/youkorr/esphome_esp-video
 *
 * SCARAB X-9 scenery: everything behind the 3D, painted one row at a time
 * by E3D's background callback. Nothing here is a picture or an asset.
 *
 * Sky: a dusk gradient, stars that twinkle, three bands of cloud lit from
 * below, a low sun cut into bars, and its glow. Two ridges stand on the
 * horizon, a far blue one and a near one of mesas with lit spires; both move
 * a little against each other as the ship slides sideways.
 *
 * Ground: the road and the desert are not guessed. Every row is the plane
 * y = GROUND_Y seen through E3D's own camera (focal, pitch, height), so the
 * road is exactly TRACK_HALF wide where the gates stand, and it slides under
 * the camera when the camera follows the ship. The row's world size per
 * pixel picks the detail: asphalt grain, dashed lanes, kerbs, a lit edge,
 * seams every SEAM units, dunes and stones -- and none of it on far rows,
 * where a pixel covers more than the detail and it would only shimmer.
 * Far rows fade to the haze colour, which is also E3D's fog colour, so a gate
 * coming out of the distance and the ground under it fade together.
 *
 * Cost: colours are made once per row; a pixel is a table lookup. */
#define CAM_Y 1.25f
#define CAM_PITCH (-9.f)
#define GROUND_Y (-1.65f)
#define SEAM 12.f
#define STAR_ROWS 0.5f
#define FAR_EXTRA 96           /* ridge tables are wider than the screen, for parallax */
#define RIDGE_N (W+FAR_EXTRA)
#define HAZE_R 236
#define HAZE_G 150
#define HAZE_B 104
typedef struct{int r,g,b;} rgbf;
typedef struct{
    int horizon;                     /* first row that is ground */
    uint16_t sky[H];                 /* the sky's own colour, row by row */
    uint8_t cloud[H];                /* how much cloud a row may carry, 0 none */
    uint16_t cloud_col[H];
    int16_t star_x[H];uint8_t star_b[H];
    uint8_t glow_row[H];             /* the sun's glow, by row */
    float wpp[H],fwd[H],step[H];     /* world units per pixel, distance ahead, distance to the next row */
    uint8_t haze[H];
    uint16_t far_col[H],near_col[H];
    uint8_t far_h[RIDGE_N],near_h[RIDGE_N],spire[RIDGE_N];
    uint8_t noise[256],wave[256],glow[256];
    int sun_x,sun_y,sun_r,glow_r,max_ridge;
} landscape;
typedef struct{const landscape *bg;float dist,camz;unsigned frame;} background_ctx;
static uint16_t mix565(uint16_t a,uint16_t b,int t){   /* t in 0..256, 256 is b */
    int ra=a>>11,ga=(a>>5)&63,ba=a&31,rb=b>>11,gb=(b>>5)&63,bb=b&31;
    return (uint16_t)(((ra+(((rb-ra)*t)>>8))<<11)|((ga+(((gb-ga)*t)>>8))<<5)|(ba+(((bb-ba)*t)>>8)));
}
static rgbf lerp3(rgbf a,rgbf b,float t){
    return (rgbf){(int)(a.r+(b.r-a.r)*t),(int)(a.g+(b.g-a.g)*t),(int)(a.b+(b.b-a.b)*t)};
}
static uint16_t c565(rgbf c){return rgb(c.r<0?0:c.r>255?255:c.r,c.g<0?0:c.g>255?255:c.g,c.b<0?0:c.b>255?255:c.b);}
static uint32_t hash32(uint32_t x){x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;x^=x>>16;return x;}
static void background_init(landscape *b){
    memset(b,0,sizeof *b);
    const float pd=-CAM_PITCH*0.0174532925f,c=cosf(pd),s=sinf(pd),dy=GROUND_Y-CAM_Y;
    /* A row is ground when its ray points below the horizontal: k = tan of
     * its angle above the view axis, the horizon is where k = tan(pitch). */
    b->horizon=H;
    for(int y=0;y<H;y++){
        float k=((float)H*.5f-(y+.5f))/F;
        float den=k*c-s;
        if(den<-1e-4f){
            if(b->horizon==H)b->horizon=y;
            float t=dy*(c+k*s)/den;          /* forward distance on the ground */
            float depth=c*t-s*dy;            /* the camera's own depth for it */
            b->fwd[y]=t;b->wpp[y]=depth/F;
            float h=1.f-expf(-t*.013f);
            b->haze[y]=(uint8_t)(h*255.f);
        }
    }
    for(int y=b->horizon;y<H;y++)b->step[y]=y+1<H?b->fwd[y]-b->fwd[y+1]:0.f;
    const int hz=b->horizon;
    /* Dusk: indigo at the top, violet, then the warm band the sun sits in. */
    static const float at[5]={0.f,.45f,.74f,.92f,1.f};
    static const rgbf col[5]={{10,8,34},{52,24,76},{148,56,78},{224,114,78},{HAZE_R,HAZE_G,HAZE_B}};
    for(int y=0;y<hz;y++){
        float f=(float)y/(float)(hz>1?hz-1:1);int i=0;while(i<3&&f>at[i+1])i++;
        b->sky[y]=c565(lerp3(col[i],col[i+1],(f-at[i])/(at[i+1]-at[i])));
    }
    for(int i=0;i<256;i++){
        float a=6.28318530718f*i/256.f;
        float w=.5f+.5f*sinf(a)*.6f+.5f*sinf(3.f*a+1.3f)*.4f;
        b->wave[i]=(uint8_t)(255.f*fmaxf(0.f,fminf(1.f,w*w)));
        b->noise[i]=(uint8_t)(hash32((uint32_t)i*2654435761u+7u)>>24);
        float g=1.f-i/255.f;b->glow[i]=(uint8_t)(255.f*g*g);
    }
    /* Stars in the dark half of the sky, at most one a row. */
    for(int y=0;y<hz;y++){
        b->star_x[y]=-1;
        if(y<hz*STAR_ROWS&&(hash32(y*911u+3u)&3u)!=0){
            b->star_x[y]=(int16_t)(hash32(y*31u+17u)%W);
            b->star_b[y]=(uint8_t)(110+hash32(y*7u+5u)%146u);
        }
    }
    /* Three bands of cloud, thin and lit from below by the sun. */
    static const float band[3][2]={{.40f,.05f},{.60f,.035f},{.80f,.03f}};
    for(int k=0;k<3;k++){
        float mid=band[k][0]*hz,half=band[k][1]*hz+1.f;
        for(int y=(int)(mid-half);y<=(int)(mid+half);y++){
            if(y<0||y>=hz)continue;
            float t=1.f-fabsf(y-mid)/half;
            b->cloud[y]=(uint8_t)(235.f*sqrtf(t));
            rgbf under={255,150,118},over={126,64,112};
            b->cloud_col[y]=c565(lerp3(over,under,band[k][0]*.9f+(y>mid?.1f:0.f)));
        }
    }
    /* The sun, low, behind the ridges, cut into bars on its lower half. */
    b->sun_r=(int)(H*.11f);b->sun_x=(int)(W*.66f);b->sun_y=hz-(int)(b->sun_r*.75f);
    b->glow_r=b->sun_r*3;
    for(int y=0;y<hz;y++){
        int d=abs(y-b->sun_y);
        if(d<b->glow_r){float g=1.f-(float)d/b->glow_r;b->glow_row[y]=(uint8_t)(150.f*g*g);}
    }
    /* Ridges: a far smooth one and a near one of flat-topped mesas, with spires. */
    float sc=H/240.f;
    for(int i=0;i<RIDGE_N;i++){
        float x=(float)i;
        float h=11.f+7.f*sinf(x*.019f+1.f)+5.f*sinf(x*.051f+2.3f)+2.5f*sinf(x*.13f+.4f);
        b->far_h[i]=(uint8_t)fmaxf(2.f,h*sc);
    }
    int i=0;uint32_t r=12345u;float level=6.f;
    while(i<RIDGE_N){
        r=hash32(r+1u);int width=18+(int)(r%56u);
        r=hash32(r+1u);float next=3.f+(float)(r%15u);
        for(int j=0;j<width&&i<RIDGE_N;j++,i++){
            float t=j<5?j/5.f:1.f;                 /* a short slope, then flat */
            b->near_h[i]=(uint8_t)fmaxf(1.f,(level+(next-level)*t)*sc);
        }
        level=next;
    }
    for(int k=0;k<9;k++){
        int at2=(int)(hash32(k*97u+11u)%(RIDGE_N-4));
        int tall=(int)((14+hash32(k*13u+5u)%16u)*sc);
        for(int j=0;j<2;j++)if(at2+j<RIDGE_N){
            int h=b->near_h[at2+j]+tall;b->near_h[at2+j]=(uint8_t)(h>250?250:h);b->spire[at2+j]=j==0?1:2;
        }
    }
    b->max_ridge=0;
    for(int k=0;k<RIDGE_N;k++){
        if(b->far_h[k]>b->max_ridge)b->max_ridge=b->far_h[k];
        if(b->near_h[k]>b->max_ridge)b->max_ridge=b->near_h[k];
    }
    for(int y=0;y<hz;y++){
        float f=(float)(hz-y)/(float)(b->max_ridge+1);
        b->far_col[y]=c565(lerp3((rgbf){HAZE_R-40,HAZE_G-48,HAZE_B+8},(rgbf){92,54,104},fminf(1.f,f*1.6f)));
        b->near_col[y]=c565(lerp3((rgbf){92,52,60},(rgbf){40,24,42},fminf(1.f,f*2.f)));
    }
}
static void sky_row(uint16_t *row,int y,int w,const background_ctx *c){
    const landscape *b=c->bg;uint16_t base=b->sky[y];
    for(int x=0;x<w;x++)row[x]=base;
    if(b->cloud[y]){
        int drift=(int)(c->frame/6u)+y*37;
        for(int x=0;x<w;x++){
            int a=(b->cloud[y]*b->wave[(x*2+drift)&255])>>8;
            if(a>6)row[x]=mix565(row[x],b->cloud_col[y],a);
        }
    }
    if(b->glow_row[y]){
        int x0=b->sun_x-b->glow_r,x1=b->sun_x+b->glow_r;if(x0<0)x0=0;if(x1>w)x1=w;
        uint16_t gc=rgb(255,196,126);
        for(int x=x0;x<x1;x++){
            int a=(b->glow_row[y]*b->glow[abs(x-b->sun_x)*255/b->glow_r])>>8;
            row[x]=mix565(row[x],gc,a);
        }
    }
    int dy=y-b->sun_y;
    if(abs(dy)<b->sun_r){
        int cut=0;
        int d0=dy+b->sun_r/2;   /* bars from a little above the middle, where the ridges do not hide them */
        if(d0>0){int per=5,gap=1+d0*3/b->sun_r;cut=(d0%per)<gap;}
        if(!cut){
            int half=(int)sqrtf((float)(b->sun_r*b->sun_r-dy*dy));
            uint16_t sc=c565(lerp3((rgbf){255,236,140},(rgbf){255,104,86},(float)(dy+b->sun_r)/(2.f*b->sun_r)));
            for(int x=b->sun_x-half;x<=b->sun_x+half;x++)if(x>=0&&x<w)row[x]=sc;
        }
    }
    if(b->star_x[y]>=0&&b->star_x[y]<w){
        int tw=b->wave[(c->frame*3u+b->star_x[y]*7)&255];
        int a=(b->star_b[y]*(96+tw*5/8))>>8;
        row[b->star_x[y]]=mix565(base,0xffff,a);
    }
    int up=b->horizon-y;
    if(up<=b->max_ridge){
        int sf=b->horizon>0?(int)(-c->camz*1.5f):0,sn=(int)(-c->camz*4.f);
        uint16_t rim_far=rgb(214,132,130),rim_near=rgb(214,112,62);
        unsigned blink=(c->frame/20u)&1u;
        for(int x=0;x<w;x++){
            int fi=x+FAR_EXTRA/2+sf,ni=x+FAR_EXTRA/2+sn;
            if(fi<0)fi=0;else if(fi>=RIDGE_N)fi=RIDGE_N-1;
            if(ni<0)ni=0;else if(ni>=RIDGE_N)ni=RIDGE_N-1;
            int hn=b->near_h[ni],hf=b->far_h[fi];
            if(up<=hn){
                if(b->spire[ni]&&up==hn)row[x]=blink?rgb(255,190,90):rgb(150,70,40);
                else row[x]=up==hn?rim_near:b->near_col[y];
            }else if(up<=hf)row[x]=up==hf?rim_far:b->far_col[y];
        }
    }
}
/* One stretch of ground in one row: a palette of eight shades picked by a
 * noise cell that follows the world, so the grain travels with the ground. */
static void ground_span(uint16_t *row,int x0,int x1,const uint16_t *pal,int32_t z12,int32_t dz12,int shift,uint32_t key,const uint8_t *noise,uint16_t stone){
    if(x0<0){z12-=x0*dz12;x0=0;}
    for(int x=x0;x<x1;x++,z12+=dz12){
        uint32_t cell=(uint32_t)(z12>>shift)+key;
        row[x]=pal[noise[cell&255u]>>5];
        if(stone&&noise[(cell*7u+13u)&255u]>249)row[x]=stone;   /* about one cell in forty */
    }
}
static void ground_row(uint16_t *row,int y,int w,const background_ctx *c){
    const landscape *b=c->bg;
    float wpp=b->wpp[y],inv=1.f/wpp,fx=b->fwd[y]+c->dist;
    int hz=b->haze[y];uint16_t haze=rgb(HAZE_R,HAZE_G,HAZE_B);
    bool mid=wpp<.30f;
    float cx=w*.5f-c->camz*inv;
    /* sand: eight shades, dunes across the way, stones on near rows */
    int dune=b->wave[(int)(fx*22.f)&255]>>6;
    uint16_t sand[8],road[8];
    static const rgbf sb[4]={{146,92,60},{154,98,64},{162,104,68},{172,112,73}};
    for(int i=0;i<8;i++){
        int k=mid?i/2:2;k+=dune-1;if(k<0)k=0;if(k>3)k=3;
        sand[i]=mix565(c565(sb[k]),haze,hz);
    }
    uint16_t stone=wpp<.09f?mix565(rgb(86,56,46),haze,hz):0;
    static const rgbf rb[4]={{38,36,45},{41,39,48},{44,42,51},{47,45,54}};
    bool seam=floorf(fx/SEAM)!=floorf((fx-b->step[y])/SEAM);
    for(int i=0;i<8;i++)road[i]=mix565(seam?rgb(22,21,27):c565(rb[mid?(i*3)/8:1]),haze,hz);
    int32_t dz12=(int32_t)(wpp*4096.f);
    int32_t zleft=(int32_t)((c->camz-(w*.5f)*wpp)*4096.f);
    uint32_t keys=hash32((uint32_t)(int32_t)floorf(fx*2.f)),keyr=hash32((uint32_t)(int32_t)floorf(fx*4.f)+99u);
    #define ZX(z) ((int)lrintf(cx+(z)*inv))
    const float hw=TRACK_HALF;
    int xs[8]={ZX(-hw),ZX(-hw+.25f),ZX(-hw+.85f),ZX(hw-.85f),ZX(hw-.25f),ZX(hw)};
    for(int i=0;i<6;i++){if(xs[i]<0)xs[i]=0;if(xs[i]>w)xs[i]=w;}
    ground_span(row,0,xs[0],sand,zleft,dz12,11,keys,b->noise,stone);
    ground_span(row,xs[5],w,sand,zleft+xs[5]*dz12,dz12,11,keys,b->noise,stone);
    uint16_t glow=mix565(rgb(255,164,64),haze,hz/2);
    uint16_t kerb=mix565(((int)floorf(fx/1.5f))&1?rgb(196,52,40):rgb(214,204,190),haze,hz);
    for(int x=xs[0];x<xs[1];x++)row[x]=glow;
    for(int x=xs[4];x<xs[5];x++)row[x]=glow;
    if(mid){
        for(int x=xs[1];x<xs[2];x++)row[x]=kerb;
        for(int x=xs[3];x<xs[4];x++)row[x]=kerb;
    }else{
        uint16_t k2=mix565(kerb,road[2],128);
        for(int x=xs[1];x<xs[2];x++)row[x]=k2;
        for(int x=xs[3];x<xs[4];x++)row[x]=k2;
    }
    ground_span(row,xs[2],xs[3],road,zleft+xs[2]*dz12,dz12,10,keyr,b->noise,0);
    if(mid&&fmodf(fx,5.f)<2.5f&&!seam){
        uint16_t lane=mix565(rgb(190,178,150),haze,hz);
        for(int s=-1;s<=1;s+=2){
            int a=ZX(s*2.6f-.07f),e=ZX(s*2.6f+.07f);if(e<=a)e=a+1;
            for(int x=a;x<e;x++)if(x>=xs[2]&&x<xs[3])row[x]=lane;
        }
    }
    #undef ZX
}
static void background(uint16_t *row,int y,int w,void *arg){
    const background_ctx *c=arg;
    if(y<c->bg->horizon)sky_row(row,y,w,c);else ground_row(row,y,w,c);
}
