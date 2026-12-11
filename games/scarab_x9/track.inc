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
enum {IT_RING,IT_PAD,IT_ROCK,IT_POD};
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
    float pods[2]={t->L*.28f,t->L*.66f};int npod=0;
    for(float s=60.f;s<t->L-50.f&&t->nit<MAX_ITEMS-8;){
        if(npod<2&&s>=pods[npod]){
            /* a row of three bonus pods across the road, as in a karting game */
            for(int k=-1;k<=1;k++)t->it[t->nit++]=(item){s,k*3.2f,IT_POD,0};
            npod++;s+=34.f;continue;
        }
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
#define RIVALS 5
#define RACERS (RIVALS+1)
#define MAX_SHOTS 12
#define POD_HIT 1.4f
enum {EV_RING=1,EV_PAD=2,EV_ROCK=4,EV_LAP=8,EV_FINISH=16,EV_WALL=32,EV_BEST=64,EV_RINGMISS=128,EV_DEAD=256,
      EV_POD=512,EV_FIRE=1024,EV_BOOM=2048,EV_HIT=4096,EV_PASS=8192,EV_BUMP=16384,EV_SHIELD=32768,EV_USE=65536};
enum {ITM_NONE,ITM_TURBO,ITM_SHIELD,ITM_MISSILE,ITM_MINE,ITM_MAGNET,ITEMS};
static const char *const item_names[ITEMS]={"","TURBO","BOUCLIER","MISSILE","MINE","AIMANT"};
static const char *const rival_names[RIVALS]={"VEGA","ORION","NOVA","RIGEL","LYRA"};
static const uint32_t rival_paint[RIVALS]={0xd8342a,0x9a5ae0,0xeeeef4,0x3ac060,0x3a86f0};
typedef struct {float s,z,vz,roll,speed,spin_t,boost_t,bubble_t,finish,skill,think_t,aim,use_t;int ship,next,item,lap;bool done;} rival;
typedef struct {float s,z,life;int kind,owner,target;bool alive;} shot;    /* owner and target: -1 the player, else a rival */
typedef struct {
    float s;                       /* the ship along the line, not wrapped: s / L is the lap */
    float z,vz,roll,speed,energy,shield,flash,boost_t,offroad;
    float time,lap_start,lap_time[MAX_LAPS],best_lap,finish;
    int lap,laps,score,rings,ring_total,chain,last_row,ship;
    int next;                       /* the next item to reach, this lap */
    unsigned events;                /* EV_* since the caller last cleared them */
    float popup_t;int popup_pts,popup_mul;
    bool done,dead,boosting,started;
    uint8_t got[MAX_ITEMS];         /* hoops and pods taken this lap */
    int item;float bubble_t,spin_t,magnet_t,bump_cd;
    int nriv;rival rv[RIVALS];shot sh[MAX_SHOTS];
    int place,start_place;uint32_t seed;
} race;
typedef struct {float steer;bool boost,use;} controls;
static void race_reset(race *r,const track *t,int ship,int laps,int nriv,uint32_t seed){
    memset(r,0,sizeof *r);
    r->energy=100.f;r->shield=ship_kinds[ship].shield;r->ship=ship;r->laps=laps;r->last_row=-1;
    r->nriv=nriv;r->seed=seed|1u;
    for(int i=0;i<t->nit;i++)if(t->it[i].kind==IT_RING)r->ring_total++;
    r->ring_total*=laps;
    /* the grid: two abreast behind the line; the player starts last */
    static const float skill[RIVALS]={1.03f,1.01f,.99f,.97f,.95f};
    for(int i=0;i<nriv;i++){
        rival *v=&r->rv[i];
        v->s=-6.f-(i/2)*7.f;v->z=(i&1)?2.2f:-2.2f;v->ship=(i*2+1)%SHIPS;
        int j=(int)(rng_next(&r->seed)%RIVALS);v->skill=skill[(i+j)%RIVALS];
        v->aim=v->z;v->think_t=.1f*i;
    }
    if(nriv){r->s=-6.f-(nriv/2)*7.f;r->z=(nriv&1)?2.2f:-2.2f;}else{r->s=-6.f;}
    r->place=nriv+1;r->start_place=r->place;
}
static float racer_s(const race *r,int i){return i<0?r->s:r->rv[i].s;}
static float racer_z(const race *r,int i){return i<0?r->z:r->rv[i].z;}
static int item_roll(race *r){
    if(!r->nriv){static const int solo[3]={ITM_TURBO,ITM_SHIELD,ITM_MAGNET};return solo[rng_next(&r->seed)%3u];}
    float f=(float)(r->place-1)/(float)r->nriv;        /* 0 leading, 1 last */
    float w[ITEMS]={0,30,18,8+50*f,30-20*f,14};
    float sum=0;for(int i=1;i<ITEMS;i++)sum+=w[i];
    float x=rng_f(&r->seed)*sum;
    for(int i=1;i<ITEMS;i++){if(x<w[i])return i;x-=w[i];}
    return ITM_TURBO;
}
/* The next racer ahead of racer `from`, within 200 units, or -2. */
static int racer_ahead(const race *r,int from){
    float s0=racer_s(r,from),best=200.f;int who=-2;
    for(int i=-1;i<r->nriv;i++){
        if(i==from)continue;
        if(i>=0&&r->rv[i].done)continue;
        float d=racer_s(r,i)-s0;
        if(d>.5f&&d<best){best=d;who=i;}
    }
    return who;
}
static void shoot(race *r,int kind,int owner){
    for(int i=0;i<MAX_SHOTS;i++)if(!r->sh[i].alive){
        shot *p=&r->sh[i];p->alive=true;p->kind=kind;p->owner=owner;
        if(kind==ITM_MISSILE){p->s=racer_s(r,owner)+2.f;p->z=racer_z(r,owner);p->life=3.f;p->target=racer_ahead(r,owner);}
        else{p->s=racer_s(r,owner)-3.f;p->z=racer_z(r,owner);p->life=25.f;p->target=-3;}
        r->events|=EV_FIRE;return;
    }
}
static void hit_racer(race *r,int i){
    r->events|=EV_BOOM;
    if(i<0){
        if(r->bubble_t>0){r->bubble_t=0;r->events|=EV_SHIELD;return;}
        r->spin_t=1.1f;r->speed*=.45f;r->shield=fmaxf(0.f,r->shield-15.f);r->flash=.6f;r->events|=EV_HIT;
    }else{
        rival *v=&r->rv[i];
        if(v->bubble_t>0){v->bubble_t=0;return;}
        v->spin_t=1.1f;v->speed*=.45f;
    }
}
static void use_item(race *r,int who,int itm){
    if(who<0)r->events|=EV_USE;
    float *boost=who<0?&r->boost_t:&r->rv[who].boost_t,*bubble=who<0?&r->bubble_t:&r->rv[who].bubble_t;
    if(itm==ITM_TURBO)*boost=2.2f;
    else if(itm==ITM_SHIELD){*bubble=8.f;if(who<0)r->shield=fminf(ship_kinds[r->ship].shield,r->shield+20.f);}
    else if(itm==ITM_MISSILE||itm==ITM_MINE)shoot(r,itm,who);
    else if(itm==ITM_MAGNET){if(who<0)r->magnet_t=7.f;else *boost=1.2f;}
}
static bool race_item(race *r,const track *t,const item *it){
    const ship_kind *k=&ship_kinds[r->ship];
    float dz=fabsf(r->z-it->lat);
    if(it->kind==IT_RING){
        if(dz<(r->magnet_t>0?2.8f:RING_HIT)){
            if(it->row==r->last_row)r->chain++;else r->chain=1;
            r->last_row=it->row;
            int mul=r->chain>5?5:r->chain;
            r->score+=100*mul;r->rings++;
            r->energy=fminf(k->boost,r->energy+10.f);r->speed+=1.2f;
            r->popup_t=1.f;r->popup_pts=100*mul;r->popup_mul=mul;
            r->events|=EV_RING;
            return true;
        }
        r->last_row=it->row;r->chain=0;r->events|=EV_RINGMISS;
    }else if(it->kind==IT_PAD){
        if(dz<PAD_HIT){r->boost_t=1.4f;r->score+=25;r->events|=EV_PAD;}
    }else if(it->kind==IT_POD){
        if(dz<POD_HIT){if(!r->item){r->item=item_roll(r);r->events|=EV_POD;}return true;}
    }else if(dz<ROCK_HIT){
        if(r->bubble_t>0){r->bubble_t=0;r->events|=EV_SHIELD;}
        else{r->shield=fmaxf(0.f,r->shield-25.f);r->speed*=.55f;r->flash=.6f;r->events|=EV_ROCK;}
        r->vz=(r->z>it->lat?1.f:-1.f)*6.f;
    }
    (void)t;
    return false;
}
static float max_curv(const track *t,float s,float ahead){
    float m=0;for(float d=4.f;d<=ahead;d+=4.f)m=fmaxf(m,fabsf(track_curv(t,s+d)));return m;
}
/* The rivals: they hold the inside of the bends, brake for what their ship
 * cannot take, go round rocks, mines and slower ships, take pods and use
 * what they get, and stay within reach of the player. */
static void rivals_tick(race *r,const track *t){
    for(int i=0;i<r->nriv;i++){
        rival *v=&r->rv[i];const ship_kind *k=&ship_kinds[v->ship];
        v->spin_t=fmaxf(0.f,v->spin_t-STEP);v->boost_t=fmaxf(0.f,v->boost_t-STEP);v->bubble_t=fmaxf(0.f,v->bubble_t-STEP);
        float km=max_curv(t,v->s,40.f);
        float vb=sqrtf(k->grip*.85f/(PUSH*km+1e-5f));
        float rb=1.f;
        if(!r->done){float d=v->s-r->s;rb=d>50.f?.94f:d<-60.f?1.07f:1.f;}
        float target=v->done?18.f:fminf(k->top*v->skill*rb,vb);
        if(v->boost_t>0)target*=1.3f;
        if(v->spin_t>0)target*=.3f;
        if(fabsf(v->z)>TRACK_HALF)target*=t->theme==TH_OCEAN?.5f:.62f;
        if(!r->started)target=0;
        v->speed+=(target-v->speed)*(v->speed<target?k->accel*.6f:2.5f)*STEP;
        v->think_t-=STEP;
        if(v->think_t<=0){
            v->think_t=.3f;
            float aim=fmaxf(-3.4f,fminf(3.4f,track_curv(t,v->s+18.f)*420.f));
            float lapbase=v->lap*t->L;
            for(int j=v->next;j<t->nit&&j<v->next+10;j++){
                const item *it=&t->it[j];float ahead=lapbase+it->s-v->s;
                if(ahead>32.f)break;
                if(ahead<0)continue;
                if(it->kind==IT_ROCK&&fabsf(it->lat-v->z)<2.4f){aim=it->lat>v->z?it->lat-3.2f:it->lat+3.2f;break;}
                if(it->kind==IT_POD&&!v->item){aim=it->lat;break;}
                if(it->kind==IT_PAD){aim=it->lat;break;}
            }
            for(int j=0;j<MAX_SHOTS;j++){
                const shot *p=&r->sh[j];
                if(p->alive&&p->kind==ITM_MINE&&p->s-v->s>0&&p->s-v->s<22.f&&fabsf(p->z-v->z)<1.8f)aim=p->z>v->z?p->z-2.6f:p->z+2.6f;
            }
            for(int j=-1;j<r->nriv;j++){
                if(j==i)continue;
                float ds=racer_s(r,j)-v->s,dz=racer_z(r,j)-v->z;
                if(ds>0&&ds<8.f&&fabsf(dz)<1.8f)aim=v->z+(v->z>0?-2.6f:2.6f);
            }
            v->aim=fmaxf(-LAT_MAX+1.f,fminf(LAT_MAX-1.f,aim));
        }
        float want=fmaxf(-k->grip,fminf(k->grip,(v->aim-v->z)*2.6f));
        v->vz+=(want-v->vz)*6.f*STEP;
        v->z=fmaxf(-LAT_MAX,fminf(LAT_MAX,v->z+v->vz*STEP));
        v->roll+=(-v->vz*2.7f-v->roll)*7.f*STEP;
        v->s+=v->speed*STEP;
        float lapbase=v->lap*t->L;
        while(v->next<t->nit&&lapbase+t->it[v->next].s<=v->s){
            const item *it=&t->it[v->next];float dz=fabsf(v->z-it->lat);
            if(it->kind==IT_POD&&dz<POD_HIT&&!v->item){
                static const int pick[5]={ITM_TURBO,ITM_MISSILE,ITM_MINE,ITM_SHIELD,ITM_MISSILE};
                v->item=pick[rng_next(&r->seed)%5u];v->use_t=1.f+rng_f(&r->seed)*3.f;
            }else if(it->kind==IT_PAD&&dz<PAD_HIT)v->boost_t=1.4f;
            else if(it->kind==IT_ROCK&&dz<ROCK_HIT){if(v->bubble_t>0)v->bubble_t=0;else v->speed*=.55f;}
            v->next++;
        }
        if(v->item){v->use_t-=STEP;if(v->use_t<=0){int itm=v->item;v->item=0;use_item(r,i,itm);}}
        if(!v->done&&v->s>=(v->lap+1)*t->L){
            v->lap++;v->next=0;
            if(v->lap>=r->laps){v->done=true;v->finish=r->time;}
        }
    }
}
static void shots_tick(race *r){
    for(int i=0;i<MAX_SHOTS;i++){
        shot *p=&r->sh[i];if(!p->alive)continue;
        p->life-=STEP;if(p->life<=0){p->alive=false;continue;}
        if(p->kind==ITM_MISSILE){
            p->s+=70.f*STEP;
            if(p->target>=-1){
                float tz=racer_z(r,p->target);p->z+=fmaxf(-14.f*STEP,fminf(14.f*STEP,tz-p->z));
                if(fabsf(racer_s(r,p->target)-p->s)<1.6f&&fabsf(tz-p->z)<1.6f){p->alive=false;hit_racer(r,p->target);}
            }
        }else if(p->life<24.5f){
            for(int j=-1;j<r->nriv;j++){
                if(fabsf(racer_s(r,j)-p->s)<1.1f&&fabsf(racer_z(r,j)-p->z)<1.4f){p->alive=false;hit_racer(r,j);break;}
            }
        }
    }
}
/* Who is ahead of whom: finished racers by their time, the rest by distance. */
static int race_place(const race *r){
    int place=1;
    for(int i=0;i<r->nriv;i++){
        const rival *v=&r->rv[i];
        if(v->done){if(!r->done||r->dead||v->finish<r->finish)place++;}
        else if(!r->done&&v->s>r->s)place++;
        else if(r->dead)place++;
    }
    return place;
}
static void race_tick(race *r,const track *t,controls in){
    if(!r->done){
    const ship_kind *k=&ship_kinds[r->ship];
    r->time+=STEP;
    if(in.use&&r->item){int itm=r->item;r->item=0;use_item(r,-1,itm);}
    r->boosting=in.boost&&r->energy>1.f;
    float target=k->top*(r->boosting?1.28f:1.f)*(r->boost_t>0?1.32f:1.f);
    if(r->spin_t>0)target*=.3f;
    bool off=fabsf(r->z)>TRACK_HALF;
    r->offroad=off?fminf(1.f,r->offroad+STEP*6.f):fmaxf(0.f,r->offroad-STEP*6.f);
    if(off)target*=t->theme==TH_OCEAN?.5f:.62f;
    r->energy=fminf(k->boost,fmaxf(0.f,r->energy+(r->boosting?-30.f:9.f)*STEP));
    float rate=r->speed<target?k->accel*(r->speed<target*.5f?.9f:.55f):2.5f;
    r->speed+=(target-r->speed)*rate*STEP;
    r->boost_t=fmaxf(0.f,r->boost_t-STEP);r->spin_t=fmaxf(0.f,r->spin_t-STEP);
    r->bubble_t=fmaxf(0.f,r->bubble_t-STEP);r->magnet_t=fmaxf(0.f,r->magnet_t-STEP);r->bump_cd=fmaxf(0.f,r->bump_cd-STEP);
    float want=fmaxf(-1.f,fminf(1.f,in.steer))*k->grip*(r->spin_t>0?.2f:1.f);
    r->vz+=(want-r->vz)*7.f*STEP;
    /* the bend pushes outwards with the square of the speed */
    float kc=track_curv(t,r->s);
    float push=-kc*r->speed*r->speed*PUSH;
    r->z+=(r->vz+push)*STEP;
    if(fabsf(r->z)>LAT_MAX){
        r->z=r->z>0?LAT_MAX:-LAT_MAX;r->vz=-r->vz*.3f;r->speed*=.985f;
        if(r->flash<=0.f)r->events|=EV_WALL;
    }
    r->roll+=(-(r->vz+push)*2.7f-r->roll)*7.f*STEP;
    r->flash=fmaxf(0.f,r->flash-STEP);r->popup_t=fmaxf(0.f,r->popup_t-STEP*.9f);
    r->s+=r->speed*STEP;
    float lapbase=r->lap*t->L;
    while(r->next<t->nit&&lapbase+t->it[r->next].s<=r->s){
        if(race_item(r,t,&t->it[r->next]))r->got[r->next]=1;
        r->next++;
    }
    /* ships touching push each other apart; the one behind loses a little */
    for(int i=0;i<r->nriv;i++){
        rival *v=&r->rv[i];float ds=v->s-r->s,dz=v->z-r->z;
        if(fabsf(ds)<2.2f&&fabsf(dz)<1.6f){
            float p=(1.6f-fabsf(dz))*.5f*(dz>0?1.f:-1.f);
            v->z+=p;r->z-=p;r->vz-=p*4.f;
            if(ds>0)r->speed*=.99f;else v->speed*=.99f;
            if(r->bump_cd<=0){r->events|=EV_BUMP;r->bump_cd=.4f;}
        }
    }
    if(r->s>=(r->lap+1)*t->L){
        float lt=r->time-r->lap_start;
        if(r->lap<MAX_LAPS)r->lap_time[r->lap]=lt;
        if(r->best_lap<=0.f||lt<r->best_lap){r->best_lap=lt;if(r->lap>0)r->events|=EV_BEST;}
        r->score+=250;
        r->lap++;r->lap_start=r->time;r->next=0;r->last_row=-1;memset(r->got,0,sizeof r->got);
        r->events|=EV_LAP;
        if(r->lap>=r->laps){r->done=true;r->finish=r->time;r->events|=EV_FINISH;r->score+=(int)(r->shield*5.f);}
    }
    if(r->shield<=0.f){r->done=true;r->dead=true;r->events|=EV_DEAD;}
    }else r->time+=STEP;
    rivals_tick(r,t);
    shots_tick(r);
    if(!r->done){
        int p=race_place(r);
        if(p<r->place&&r->nriv){r->score+=50*(r->place-p);r->events|=EV_PASS;}
        r->place=p;
    }
}
/* After the player finishes, the others race on until they have all finished. */
static void race_settle(race *r,const track *t){
    for(int n=0;n<120*300;n++){
        bool all=true;for(int i=0;i<r->nriv;i++)all&=r->rv[i].done;
        if(all)break;
        r->time+=STEP;rivals_tick(r,t);shots_tick(r);
    }
    for(int i=0;i<r->nriv;i++)if(!r->rv[i].done){r->rv[i].done=true;r->rv[i].finish=r->time+1.f+i;}
    r->place=race_place(r);
}
/* The automatic pilot of the benchmark and the attract mode: aims for the
 * next hoop or pod, away from the next rock, leans against the bend, and
 * uses what it picks up. */
static controls autopilot(const race *r,const track *t){
    float aim=0,ahead_at=20.f;bool found=false;
    for(int i=r->next;i<t->nit&&i<r->next+8;i++){
        const item *it=&t->it[i];float ahead=r->lap*t->L+it->s-r->s;
        if(ahead>32.f)break;
        if(it->kind==IT_ROCK&&ahead>0&&fabsf(it->lat-r->z)<2.6f){aim=it->lat>r->z?it->lat-3.4f:it->lat+3.4f;ahead_at=ahead;found=true;break;}
    }
    for(int i=r->next;!found&&i<t->nit&&i<r->next+6;i++){
        const item *it=&t->it[i];float ahead=r->lap*t->L+it->s-r->s;
        if(ahead>45.f)break;
        if(ahead<0)continue;
        if(it->kind==IT_RING||it->kind==IT_PAD||(it->kind==IT_POD&&!r->item)){aim=it->lat;ahead_at=ahead;found=true;break;}
    }
    if(!found)aim=0;
    float kc=track_curv(t,r->s+6.f);
    float push=-kc*r->speed*r->speed*PUSH;
    const ship_kind *k=&ship_kinds[r->ship];
    float tt=ahead_at/fmaxf(r->speed,5.f);
    float want=(aim-r->z)/fmaxf(tt,.14f)-r->vz*.3f-push;
    bool use=r->item&&(r->item!=ITM_MISSILE||racer_ahead(r,-1)>=0);
    return (controls){.steer=fmaxf(-1.f,fminf(1.f,want/k->grip)),.boost=r->energy>60.f&&fabsf(kc)<.003f,.use=use};
}
