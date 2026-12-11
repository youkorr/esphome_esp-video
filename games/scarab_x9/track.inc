/* SCARAB X-9 circuits and race rules.
 *
 * A circuit is a centre line described by its curvature along the way, one
 * sample a unit, closed: its curvature is scaled so the heading turns once
 * round in a lap. Everything is placed in track space -- s along the line,
 * lat across it -- and the frame turns that into the camera's world: the
 * camera sits on the line, looking along it, and what is ahead bends away
 * by the heading the line takes from there. The painted road and the 3D
 * objects both read the same bend tables, so they stay together. */
#define TRACK_HALF 6.f
#define MAX_TRACK 2400
#define TRACK_SCALE 1.5f   /* the drawn segments are stretched by this */
#define MAX_ITEMS 160
#define BEND_N 160          /* the bend tables reach this far ahead */
#define DRAW_FAR 105.f      /* objects further than this are not drawn */
#define SHIP_X 7.f          /* the ship is this far ahead of the camera */
#define RING_HIT 1.05f
#define PAD_HIT 1.6f
#define ROCK_HIT 1.25f
#define LAT_MAX (TRACK_HALF+3.2f)
#define PUSH .22f          /* how hard a bend throws the ship outwards */
enum {TH_DESERT,TH_FOREST,TH_OCEAN,TH_TUNNEL,THEMES};
enum {IT_RING,IT_PAD,IT_ROCK};
typedef struct {float len,curv;} seg;
typedef struct {const char *name;int theme;const seg *segs;int nseg;uint32_t seed;} track_def;
/* lengths in units, curvature in turns per 1000 units before scaling */
static const seg segs_canyon[]={{120,0},{90,3.2f},{60,0},{70,-2.4f},{80,1.6f},{110,0},{120,2.6f},{50,0},{60,-3.0f},{90,2.2f},{60,0}};
static const seg segs_forest[]={{90,0},{60,4.0f},{50,-4.0f},{60,4.0f},{80,0},{100,2.4f},{40,0},{70,-3.2f},{70,3.6f},{90,1.4f},{60,0}};
static const seg segs_ocean[]={{150,0},{140,1.6f},{90,0},{110,1.8f},{60,-1.2f},{120,0},{120,1.4f},{80,0}};
static const seg segs_tunnel[]={{80,0},{40,5.0f},{40,0},{40,-5.0f},{60,0},{70,4.2f},{30,0},{50,4.8f},{50,-3.0f},{60,3.4f},{50,0}};
#define TRACKS 4
static const track_def track_defs[TRACKS]={
    {"CANYON",TH_DESERT,segs_canyon,(int)(sizeof segs_canyon/sizeof *segs_canyon),11u},
    {"FORET",TH_FOREST,segs_forest,(int)(sizeof segs_forest/sizeof *segs_forest),23u},
    {"OCEAN",TH_OCEAN,segs_ocean,(int)(sizeof segs_ocean/sizeof *segs_ocean),37u},
    {"TUNNEL NEON",TH_TUNNEL,segs_tunnel,(int)(sizeof segs_tunnel/sizeof *segs_tunnel),53u},
};
typedef struct {float s,lat;uint8_t kind,row;} item;
typedef struct {
    int n;float L;int theme;const char *name;
    float k[MAX_TRACK];             /* curvature, radians per unit */
    float head[MAX_TRACK+1];        /* heading from the start line */
    float mx[MAX_TRACK],my[MAX_TRACK];  /* the outline, closed, for the map */
    float minx,maxx,miny,maxy;
    item it[MAX_ITEMS];int nit;
} track;
static uint32_t rng_next(uint32_t *s){*s^=*s<<13;*s^=*s>>17;*s^=*s<<5;return *s;}
static float rng_f(uint32_t *s){return (rng_next(s)>>8)*(1.f/16777216.f);}
static float track_curv(const track *t,float s){
    int i=(int)floorf(s);float f=s-i;
    i%=t->n;if(i<0)i+=t->n;
    return t->k[i]+(t->k[(i+1)%t->n]-t->k[i])*f;
}
static void track_build(track *t,int id){
    const track_def *d=&track_defs[id];
    memset(t,0,sizeof *t);t->theme=d->theme;t->name=d->name;
    int n=0;for(int i=0;i<d->nseg;i++)n+=(int)(d->segs[i].len*TRACK_SCALE);
    if(n>MAX_TRACK)n=MAX_TRACK;
    t->n=n;t->L=(float)n;
    /* raw curvature, then eased: a moving average of 24 units, so a bend
     * grows in and out instead of starting at once */
    static float raw[MAX_TRACK];
    int at=0;
    for(int i=0;i<d->nseg&&at<n;i++)for(int j=0;j<(int)(d->segs[i].len*TRACK_SCALE)&&at<n;j++)raw[at++]=d->segs[i].curv;
    float sum=0;
    for(int i=0;i<n;i++){
        float a=0;for(int j=-12;j<12;j++)a+=raw[((i+j)%n+n)%n];
        t->k[i]=a/24.f;sum+=t->k[i];
    }
    float sc=sum!=0.f?6.28318530718f/fabsf(sum):0.f;   /* one turn a lap, the way it was drawn */
    for(int i=0;i<n;i++)t->k[i]*=sc;
    /* heading and outline; the outline's small closing error is spread over the lap */
    float x=0,y=0;t->head[0]=0;
    for(int i=0;i<n;i++){
        t->mx[i]=x;t->my[i]=y;
        float h=t->head[i];x+=cosf(h);y+=sinf(h);t->head[i+1]=h+t->k[i];
    }
    t->minx=t->miny=1e9f;t->maxx=t->maxy=-1e9f;
    for(int i=0;i<n;i++){
        float f=(float)i/n;t->mx[i]-=x*f;t->my[i]-=y*f;
        if(t->mx[i]<t->minx)t->minx=t->mx[i];
        if(t->mx[i]>t->maxx)t->maxx=t->mx[i];
        if(t->my[i]<t->miny)t->miny=t->my[i];
        if(t->my[i]>t->maxy)t->maxy=t->my[i];
    }
    /* items: rows of hoops weaving across the road, boost pads on the
     * straighter parts, rocks to avoid -- never within 50 units of the line */
    uint32_t r=d->seed*2654435761u+1u;int row=0;
    for(float s=60.f;s<t->L-50.f&&t->nit<MAX_ITEMS-8;){
        float pick=rng_f(&r);
        if(pick<.5f){
            int cnt=4+(int)(rng_f(&r)*3.f);float lat0=(rng_f(&r)-.5f)*6.f,amp=.5f+rng_f(&r)*1.2f;
            row++;
            for(int k=0;k<cnt&&t->nit<MAX_ITEMS;k++){
                float lat=lat0+amp*sinf(k*.7f);
                lat=fmaxf(-4.f,fminf(4.f,lat));
                t->it[t->nit++]=(item){s+k*7.f,lat,IT_RING,(uint8_t)row};
            }
            s+=cnt*7.f+28.f;
        }else if(pick<.72f&&fabsf(track_curv(t,s))<.004f){
            t->it[t->nit++]=(item){s,(rng_f(&r)<.5f?-2.6f:2.6f),IT_PAD,0};
            s+=36.f;
        }else{
            float lat=(rng_f(&r)-.5f)*8.f;
            t->it[t->nit++]=(item){s,lat,IT_ROCK,0};
            if(rng_f(&r)<.4f&&t->nit<MAX_ITEMS)t->it[t->nit++]=(item){s+12.f,lat>0?lat-4.f:lat+4.f,IT_ROCK,0};
            s+=40.f;
        }
    }
}
/* What the camera sees from track position s0 looking along the line: for
 * every unit d ahead, the heading relative to the camera and where the line
 * is in the camera's world (forward fx, sideways fz). Then the same,
 * resampled by forward distance, for the painted road. */
typedef struct {
    float head_abs;                 /* the line's heading at the camera, for the sky */
    float h[BEND_N],fx[BEND_N],fz[BEND_N];
    float lat_at[BEND_N],half_at[BEND_N];  /* indexed by whole units of forward distance */
    float far_x,far_lat,far_slope,far_half;
} bend;
static void bend_build(bend *b,const track *t,float s0){
    float h=0,x=0,z=0;
    int i0=(int)floorf(s0);float f0=s0-i0;
    b->head_abs=t->head[((i0%t->n)+t->n)%t->n]+t->k[((i0%t->n)+t->n)%t->n]*f0;
    for(int d=0;d<BEND_N;d++){
        b->h[d]=h;b->fx[d]=x;b->fz[d]=z;
        float k=track_curv(t,s0+d+.5f);
        float hm=h+k*.5f;x+=cosf(hm);z+=sinf(hm);h+=k;
    }
    int j=0;
    for(int xi=0;xi<BEND_N;xi++){
        while(j<BEND_N-2&&b->fx[j+1]<(float)xi)j++;
        float span=b->fx[j+1]-b->fx[j],u=span>1e-4f?((float)xi-b->fx[j])/span:0.f;
        u=fmaxf(0.f,fminf(1.f,u));
        float hh=b->h[j]+(b->h[j+1]-b->h[j])*u;
        b->lat_at[xi]=b->fz[j]+(b->fz[j+1]-b->fz[j])*u;
        float c=cosf(hh);if(c<.3f)c=.3f;
        b->half_at[xi]=TRACK_HALF/c;
    }
    float hl=b->h[BEND_N-1];
    b->far_x=(float)(BEND_N-1);b->far_lat=b->lat_at[BEND_N-1];
    float sl=tanf(hl);if(sl>3.f)sl=3.f;if(sl<-3.f)sl=-3.f;
    b->far_slope=sl;b->far_half=b->half_at[BEND_N-1];
}
/* A point in track space d units ahead of the camera, lat across, to the
 * camera's world, with the line's heading there in degrees. */
static void bend_place(const bend *b,float d,float lat,float *wx,float *wz,float *yaw){
    d=fmaxf(0.f,fminf(BEND_N-1.001f,d));
    int i=(int)d;float u=d-i;
    float h=b->h[i]+(b->h[i+1]-b->h[i])*u;
    float x=b->fx[i]+(b->fx[i+1]-b->fx[i])*u,z=b->fz[i]+(b->fz[i+1]-b->fz[i])*u;
    *wx=x-sinf(h)*lat;*wz=z+cosf(h)*lat;*yaw=h*57.2957795f;
}

/* ── The race ──────────────────────────────────────────────────────────── */
#define STEP (1.f/120.f)
#define MAX_LAPS 5
enum {EV_RING=1,EV_PAD=2,EV_ROCK=4,EV_LAP=8,EV_FINISH=16,EV_WALL=32,EV_BEST=64,EV_RINGMISS=128,EV_DEAD=256};
typedef struct {
    float s;                       /* the ship along the line, not wrapped: s / L is the lap */
    float z,vz,roll,speed,energy,shield,flash,boost_t,offroad;
    float time,lap_start,lap_time[MAX_LAPS],best_lap;
    int lap,laps,score,rings,ring_total,chain,last_row,ship;
    int next;                       /* the next item to reach, this lap */
    unsigned events;                /* EV_* since the caller last cleared them */
    float popup_t;int popup_pts,popup_mul;
    bool done,dead,boosting,started;
    uint8_t got[MAX_ITEMS];         /* hoops taken this lap */
} race;
typedef struct {float steer;bool boost;} controls;
static void race_reset(race *r,const track *t,int ship,int laps){
    memset(r,0,sizeof *r);
    r->speed=0;r->energy=100.f;r->shield=ship_kinds[ship].shield;r->ship=ship;r->laps=laps;r->best_lap=0;r->last_row=-1;
    for(int i=0;i<t->nit;i++)if(t->it[i].kind==IT_RING)r->ring_total++;
    r->ring_total*=laps;
}
static bool race_item(race *r,const track *t,const item *it){
    const ship_kind *k=&ship_kinds[r->ship];
    float dz=fabsf(r->z-it->lat);
    if(it->kind==IT_RING){
        if(dz<RING_HIT){
            if(it->row==r->last_row)r->chain++;else r->chain=1;
            r->last_row=it->row;
            int mul=r->chain>5?5:r->chain;
            r->score+=100*mul;r->rings++;
            r->energy=fminf(k->boost,r->energy+10.f);r->speed+=1.2f;
            r->popup_t=1.f;r->popup_pts=100*mul;r->popup_mul=mul;
            r->events|=EV_RING;
            return true;
        }else{
            if(it->row==r->last_row||r->last_row<0){r->chain=0;r->events|=EV_RINGMISS;}
            r->last_row=it->row;r->chain=0;
        }
    }else if(it->kind==IT_PAD){
        if(dz<PAD_HIT){r->boost_t=1.4f;r->score+=25;r->events|=EV_PAD;}
    }else if(dz<ROCK_HIT){
        r->shield=fmaxf(0.f,r->shield-25.f);r->speed*=.55f;r->flash=.6f;r->events|=EV_ROCK;
        r->vz=(r->z>it->lat?1.f:-1.f)*6.f;
    }
    (void)t;
    return false;
}
static void race_tick(race *r,const track *t,controls in){
    if(r->done)return;
    const ship_kind *k=&ship_kinds[r->ship];
    r->time+=STEP;
    r->boosting=in.boost&&r->energy>1.f;
    float target=k->top*(r->boosting?1.28f:1.f)*(r->boost_t>0?1.32f:1.f);
    bool off=fabsf(r->z)>TRACK_HALF;
    r->offroad=off?fminf(1.f,r->offroad+STEP*6.f):fmaxf(0.f,r->offroad-STEP*6.f);
    if(off)target*=t->theme==TH_OCEAN?.5f:.62f;
    r->energy=fminf(k->boost,fmaxf(0.f,r->energy+(r->boosting?-30.f:9.f)*STEP));
    float rate=r->speed<target?k->accel*(r->speed<target*.5f?.9f:.55f):2.5f;
    r->speed+=(target-r->speed)*rate*STEP;
    r->boost_t=fmaxf(0.f,r->boost_t-STEP);
    float want=fmaxf(-1.f,fminf(1.f,in.steer))*k->grip;
    r->vz+=(want-r->vz)*7.f*STEP;
    /* the bend pushes outwards with the square of the speed */
    float kc=track_curv(t,r->s);
    float push=-kc*r->speed*r->speed*PUSH;
    r->z+=(r->vz+push)*STEP;
    if(fabsf(r->z)>LAT_MAX){
        r->z=r->z>0?LAT_MAX:-LAT_MAX;r->vz=-r->vz*.3f;r->speed*=.985f;
        if(!(r->events&EV_WALL)&&r->flash<=0.f){r->events|=EV_WALL;}
    }
    r->roll+=(-(r->vz+push)*2.7f-r->roll)*7.f*STEP;
    r->flash=fmaxf(0.f,r->flash-STEP);r->popup_t=fmaxf(0.f,r->popup_t-STEP*.9f);
    r->s+=r->speed*STEP;
    /* items between prev and s, in this lap's frame */
    float lapbase=r->lap*t->L;
    while(r->next<t->nit&&lapbase+t->it[r->next].s<=r->s){
        if(race_item(r,t,&t->it[r->next]))r->got[r->next]=1;
        r->next++;
    }
    if(r->s>=(r->lap+1)*t->L){
        float lt=r->time-r->lap_start;
        if(r->lap<MAX_LAPS)r->lap_time[r->lap]=lt;
        if(r->best_lap<=0.f||lt<r->best_lap){r->best_lap=lt;if(r->lap>0)r->events|=EV_BEST;}
        r->score+=250;
        r->lap++;r->lap_start=r->time;r->next=0;r->last_row=-1;memset(r->got,0,sizeof r->got);
        r->events|=EV_LAP;
        if(r->lap>=r->laps){r->done=true;r->events|=EV_FINISH;r->score+=(int)(r->shield*5.f);}
    }
    if(r->shield<=0.f){r->done=true;r->dead=true;r->events|=EV_DEAD;}
}
/* The automatic pilot of the benchmark and the attract mode: aims for the
 * next hoop, away from the next rock, and leans against the bend. */
static controls autopilot(const race *r,const track *t){
    float aim=0,ahead_at=20.f;bool found=false;
    /* a rock close ahead comes first */
    for(int i=r->next;i<t->nit&&i<r->next+8;i++){
        const item *it=&t->it[i];float ahead=r->lap*t->L+it->s-r->s;
        if(ahead>32.f)break;
        if(it->kind==IT_ROCK&&ahead>0&&fabsf(it->lat-r->z)<2.6f){aim=it->lat>r->z?it->lat-3.4f:it->lat+3.4f;ahead_at=ahead;found=true;break;}
    }
    for(int i=r->next;!found&&i<t->nit&&i<r->next+6;i++){
        const item *it=&t->it[i];float ahead=r->lap*t->L+it->s-r->s;
        if(ahead>45.f)break;
        if(ahead<0)continue;
        if(it->kind==IT_RING||it->kind==IT_PAD){aim=it->lat;ahead_at=ahead;found=true;break;}
        if(it->kind==IT_ROCK&&ahead<30.f&&fabsf(it->lat-r->z)<2.4f){aim=it->lat>r->z?it->lat-3.2f:it->lat+3.2f;ahead_at=ahead;found=true;break;}
    }
    if(!found)aim=0;
    float kc=track_curv(t,r->s+6.f);
    float push=-kc*r->speed*r->speed*PUSH;
    const ship_kind *k=&ship_kinds[r->ship];
    float tt=ahead_at/fmaxf(r->speed,5.f);
    float want=(aim-r->z)/fmaxf(tt,.14f)-r->vz*.3f-push;
    return (controls){.steer=fmaxf(-1.f,fminf(1.f,want/k->grip)),.boost=r->energy>60.f&&fabsf(kc)<.003f};
}
