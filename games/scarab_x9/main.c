/* SCARAB X-9 - an original antigravity racer for the ESP32-P4 Launcher, on
 * the SDK 0.9 E3D renderer. No proprietary assets: every mesh, picture and
 * sound is made by this code.
 *
 * v0.4: five rival ships to race, bonus pods with missiles, mines, turbo,
 * shield and magnet (the karting way), a championship over the four
 * circuits with points for each place, and light: halos on every lamp and
 * engine, pools of light on the ground under lamps, neon and headlights,
 * and the scene's light riding with the ship. v0.3 brought the menus, the
 * pause, saves, the four circuits, hoops, three ships and the sound. */
#include "e3d.h"
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#ifndef SCARAB_HOST
#include "papp/papp.h"
#include "p4g_papp.h"
#include <sys/stat.h>
#endif
#ifndef SCARAB_W
#define SCARAB_W 400
#endif
#ifndef SCARAB_BENCH
#define SCARAB_BENCH 0
#endif
#define W SCARAB_W
#define H (W*3/5)
#define F (W*.55f)
#define SHIP_S .62f
#define HOVER_Y (-1.05f)
static float clampf(float x,float a,float b){return x<a?a:x>b?b:x;}
static uint16_t rgb(int r,int g,int b){return (uint16_t)(((r&248)<<8)|((g&252)<<3)|(b>>3));}
#include "model.inc"
#include "track.inc"
#include "scenery.inc"
#include "sound.inc"

/* ── Saved settings and records ────────────────────────────────────────── */
#define LAP_CHOICES 2
#define MODES 3
enum {MODE_RACE,MODE_CHAMP,MODE_SOLO};
static const int lap_counts[LAP_CHOICES]={3,4};
typedef struct {
    int ship,track,laps_i,music,sound,mode,champ_best,champ_wins;
    float best_time[TRACKS][LAP_CHOICES],best_lap[TRACKS][LAP_CHOICES];
    int best_score[TRACKS][LAP_CHOICES],best_place[TRACKS][LAP_CHOICES];
} save_data;
static void save_defaults(save_data *s){memset(s,0,sizeof *s);s->music=1;s->sound=1;}
static bool save_write(const save_data *s,const char *path){
    FILE *f=fopen(path,"w");if(!f)return false;
    fprintf(f,"scarab_x9 1\nship %d\ntrack %d\nlaps %d\nmusic %d\nsound %d\nmode %d\nchamp %d %d\n",
        s->ship,s->track,s->laps_i,s->music,s->sound,s->mode,s->champ_best,s->champ_wins);
    for(int t=0;t<TRACKS;t++)for(int l=0;l<LAP_CHOICES;l++)
        fprintf(f,"rec %d %d %.3f %.3f %d %d\n",t,l,(double)s->best_time[t][l],(double)s->best_lap[t][l],s->best_score[t][l],s->best_place[t][l]);
    return fclose(f)==0;
}
static bool save_read(save_data *s,const char *path){
    save_defaults(s);
    FILE *f=fopen(path,"r");if(!f)return false;
    char line[112];bool ok=false;
    while(fgets(line,sizeof line,f)){
        int a,b,c,d=0;double x,y;
        if(!strncmp(line,"scarab_x9 1",11))ok=true;
        else if(sscanf(line,"ship %d",&a)==1&&a>=0&&a<SHIPS)s->ship=a;
        else if(sscanf(line,"track %d",&a)==1&&a>=0&&a<TRACKS)s->track=a;
        else if(sscanf(line,"laps %d",&a)==1&&a>=0&&a<LAP_CHOICES)s->laps_i=a;
        else if(sscanf(line,"music %d",&a)==1)s->music=a!=0;
        else if(sscanf(line,"sound %d",&a)==1)s->sound=a!=0;
        else if(sscanf(line,"mode %d",&a)==1&&a>=0&&a<MODES)s->mode=a;
        else if(sscanf(line,"champ %d %d",&a,&b)==2&&a>=0&&b>=0){s->champ_best=a;s->champ_wins=b;}
        else if(sscanf(line,"rec %d %d %lf %lf %d %d",&a,&b,&x,&y,&c,&d)>=5&&a>=0&&a<TRACKS&&b>=0&&b<LAP_CHOICES){
            s->best_time[a][b]=(float)x;s->best_lap[a][b]=(float)y;s->best_score[a][b]=c;s->best_place[a][b]=d;
        }
    }
    fclose(f);return ok;
}

/* ── The world ─────────────────────────────────────────────────────────── */
typedef struct {
    e3d_mesh *ship[SHIPS],*rival_near[RIVALS],*rival_far[RIVALS];
    e3d_mesh *cube,*core,*ring,*ring_far,*pine,*rock,*buoy,*arch,*arch_glow,*pad,*disc,*pod;
} assets;
static bool assets_open(assets *a){
    for(int i=0;i<SHIPS;i++)if(!(a->ship[i]=ship_mesh(i)))return false;
    for(int i=0;i<RIVALS;i++){
        int k=(i*2+1)%SHIPS;
        if(!(a->rival_near[i]=ship_mesh_lod(k,1,rival_paint[i])))return false;
        if(!(a->rival_far[i]=ship_mesh_lod(k,2,rival_paint[i])))return false;
    }
    a->cube=cube_mesh();a->core=e3d_mesh_sphere(1.f,8,4,255,140,45);a->ring=ring_mesh();a->ring_far=ring_mesh_n(10,3);a->pine=pine_mesh();
    a->rock=rock_mesh();a->buoy=buoy_mesh();a->arch=arch_mesh();a->arch_glow=arch_glow_mesh();a->pad=pad_mesh();a->disc=disc_mesh();a->pod=pod_mesh();
    return a->cube&&a->core&&a->ring&&a->ring_far&&a->pine&&a->rock&&a->buoy&&a->arch&&a->arch_glow&&a->pad&&a->disc&&a->pod;
}
static void assets_close(assets *a){
    e3d_mesh **all=(e3d_mesh **)a;
    for(size_t i=0;i<sizeof *a/sizeof(e3d_mesh *);i++)if(all[i])e3d_mesh_free(all[i]);
    memset(a,0,sizeof *a);
}
/* A glow drawn over the picture: a point in the camera's world, how big it
 * is there, its colour and strength. */
typedef struct {float x,y,z,r;uint16_t col;int str;} halo;
#define MAX_HALOS 48
typedef struct {
    e3d_t *e;assets *a;track *t;landscape *land;bend *bd;background_ctx *ctx;int theme_ready;
    halo hl[MAX_HALOS];int nhalo;float camz;
} world;
static void world_theme(world *w){
    if(w->theme_ready==w->t->theme+1)return;
    landscape_init(w->land,w->t->theme);w->theme_ready=w->t->theme+1;
    const theme_def *T=&themes[w->t->theme];
    e3d_params *p=e3d_params_get(w->e);
    p->ambient=T->ambient;p->diffuse=.85f;p->specular=.70f;p->shininess=20.f;
    p->dither=true;p->aa=2;p->shadows=false;p->fog_density=T->fog;p->fog_keep_bg=true;p->fog_rgb565=c565(T->haze);
    e3d_light *l=e3d_light_get(w->e);l->r=(float)T->light.r;l->g=(float)T->light.g;l->b=(float)T->light.b;
}
static void add_halo(world *w,float x,float y,float z,float r,uint32_t c,int str){
    if(w->nhalo<MAX_HALOS)w->hl[w->nhalo++]=(halo){x,y,z,r,rgb((int)(c>>16)&255,(int)(c>>8)&255,(int)c&255),str};
}
static void add_pool(world *w,float fx,float fz,float rx,float rz,uint32_t c,int str){
    background_ctx *x=w->ctx;
    if(x->npool<MAX_POOLS)x->pool[x->npool++]=(light_pool){fx,fz,rx,rz,rgb((int)(c>>16)&255,(int)(c>>8)&255,(int)c&255),str};
}
static bool is_day(int th){return th==TH_FOREST||th==TH_OCEAN;}
/* A ship: the player's own or a rival, with its shadow, engines, their light
 * and, while it lasts, its shield bubble. */
static void draw_ship(world *w,const e3d_mesh *m,int kind,float d,float lat,float vz,float roll,float spin_t,float bubble_t,bool boost,float speed,unsigned frame,bool lit_road){
    e3d_t *e=w->e;assets *a=w->a;const ship_kind *k=&ship_kinds[kind];const int th=w->t->theme;
    float wx,wz,yaw;bend_place(w->bd,d,lat,&wx,&wz,&yaw);
    float sy=HOVER_Y+.035f*sinf(frame*.16f+d);
    float syaw=yaw+clampf(vz*1.6f,-12.f,12.f)+(spin_t>0?spin_t/1.1f*720.f:0.f);
    object(e,a->disc,wx+.1f,GROUND_Y+.02f,wz,1.7f*SHIP_S/.62f,1,1.25f*SHIP_S/.62f,syaw,0,E3D_UNLIT|E3D_FLOOR,th==TH_TUNNEL?0x050308:0x1d1618);
    object(e,m,wx,sy,wz,SHIP_S,SHIP_S,SHIP_S,syaw,roll,0,-1);
    e3d_mat mm;model(&mm,wx,sy,wz,SHIP_S,SHIP_S,SHIP_S,syaw,roll);
    for(int j=0;j<k->neng;j++){
        float p[3]={k->eng[j].x,k->eng[j].y,k->eng[j].z};e3d_apply(&mm,p);
        float pulse=(.62f+.07f*sinf(frame*.44f+j))*k->eng[j].r*SHIP_S/.62f;
        if(boost)pulse*=1.35f;
        float len=.25f*SHIP_S/.62f*(1.f+speed*.02f);
        object(e,a->core,p[0],p[1],p[2],len,pulse,pulse,syaw,roll,E3D_UNLIT,(int32_t)k->glow);
        object(e,a->core,p[0]-.05f,p[1],p[2],len*.55f,pulse*.5f,pulse*.5f,syaw,roll,E3D_UNLIT,(int32_t)k->glow_core);
        add_halo(w,p[0]-.15f,p[1],p[2],k->eng[j].r*(boost?2.4f:1.7f),k->glow,boost?230:170);
    }
    /* the engines light the ground behind, the nose lights the road ahead */
    add_pool(w,wx-1.6f,wz,2.4f,1.7f,k->glow,boost?170:120);
    if(lit_road){
        int hs=is_day(th)?45:95;
        float h=yaw*0.0174533f;
        for(int i=0;i<3;i++){
            float ah=4.f+i*4.5f;
            add_pool(w,wx+cosf(h)*ah,wz+sinf(h)*ah,2.2f+i*.7f,1.1f+i*.6f,0xfff0d0,hs-i*20);
        }
    }
    if(bubble_t>0&&(bubble_t>1.5f||((frame/4u)&1u)))
        object(e,a->core,wx,sy+.15f,wz,2.0f,1.0f,1.5f,syaw,0,E3D_UNLIT|E3D_WIRE,0x60f0ff);
}
/* Everything on the road and beside it, then the ships. */
static void render_world(world *w,const race *r,unsigned frame,bool attract){
    e3d_t *e=w->e;assets *a=w->a;const track *t=w->t;const int th=t->theme;
    float scam=r->s-SHIP_X,camz=r->z*.5f;
    bend_build(w->bd,t,scam);
    background_ctx *cx=w->ctx;
    cx->bg=w->land;cx->bd=w->bd;cx->scam=scam;cx->camz=camz;cx->frame=frame;cx->npool=0;
    cx->sky_key=hash32((uint32_t)lrintf(w->bd->head_abs*F)*7u^(uint32_t)(int32_t)lrintf(camz*4.f)*131u^(frame/6u)*977u^(uint32_t)th*31337u)|1u;
    w->nhalo=0;w->camz=camz;
    e3d_camera *cam=e3d_cam(e);cam->pos[0]=0;cam->pos[1]=CAM_Y;cam->pos[2]=camz;cam->pitch=CAM_PITCH;cam->heading=0;cam->tilt=0;
    float wx,wz,yaw;
    /* the scene's light rides above and ahead of the ship, so its shape
     * always reads, with a highlight on the canopy */
    {float sx,sz,sy2;bend_place(w->bd,SHIP_X,r->z,&sx,&sz,&sy2);(void)sy2;
     e3d_light *l=e3d_light_get(e);l->pos[0]=sx+3.f;l->pos[1]=3.5f;l->pos[2]=sz-2.5f;}
    const float P=th==TH_TUNNEL?9.f:th==TH_FOREST?8.f:th==TH_OCEAN?12.f:10.f;
    for(float g=ceilf(scam/P)*P;g<scam+DRAW_FAR;g+=P){
        float d=g-scam;if(d<.5f)continue;
        int gi=(int)lrintf(g/P);uint32_t hsh=hash32((uint32_t)gi*2654435761u);
        if(th==TH_TUNNEL){
            uint32_t neon=(gi&1)?0xff40d0:0x40e8ff;
            bend_place(w->bd,d,0,&wx,&wz,&yaw);
            object(e,a->arch,wx,GROUND_Y,wz,1,1,1,yaw,0,E3D_FLAT,-1);
            object(e,a->arch_glow,wx,GROUND_Y,wz,1,1,1,yaw,0,E3D_UNLIT|E3D_FLAT,(int32_t)neon);
            if(d<70.f){
                add_pool(w,wx,wz,1.6f,7.5f,neon,150);
                float h=yaw*0.0174533f;
                for(int s=-1;s<=1;s+=2)add_halo(w,wx-sinf(h)*s*4.1f,GROUND_Y+5.5f,wz+cosf(h)*s*4.1f,.9f,neon,120);
            }
            continue;
        }
        for(int s=-1;s<=1;s+=2){
            if(th==TH_DESERT){
                bend_place(w->bd,d,s*(TRACK_HALF+.9f),&wx,&wz,&yaw);
                uint32_t lc=(gi&3)?0xffa14a:0x63e3ff;
                object(e,a->cube,wx,GROUND_Y+1.05f,wz,.11f,1.05f,.11f,yaw,0,E3D_FLAT,0x2b3036);
                object(e,a->cube,wx,GROUND_Y+2.18f,wz,.17f,.09f,.17f,yaw,0,E3D_UNLIT,(int32_t)lc);
                add_halo(w,wx,GROUND_Y+2.18f,wz,.7f,lc,190);
                if(d<70.f){bend_place(w->bd,d,s*(TRACK_HALF-.6f),&wx,&wz,&yaw);add_pool(w,wx,wz,2.4f,2.2f,lc,110);}
                if(((hsh>>(s>0?3:7))&7u)==0){
                    float lat=s*(13.f+(float)((hsh>>11)&7u));
                    bend_place(w->bd,d,lat,&wx,&wz,&yaw);
                    float sc=.9f+(float)((hsh>>16)&3u)*.5f;
                    object(e,a->rock,wx,GROUND_Y+sc*.3f,wz,sc*1.4f,sc*.8f,sc*1.2f,yaw+(float)(hsh&255u),0,E3D_FLAT,-1);
                }
            }else if(th==TH_FOREST){
                float lat=s*(TRACK_HALF+3.f+(float)((hsh>>(s>0?2:6))&3u)*1.2f);
                bend_place(w->bd,d,lat,&wx,&wz,&yaw);
                float sc=.8f+(float)((hsh>>12)&3u)*.15f;
                object(e,a->pine,wx,GROUND_Y,wz,sc,sc,sc,(float)(hsh&255u),0,0,-1);
                if(d<55.f&&((hsh>>(s>0?20:24))&1u)){
                    bend_place(w->bd,d+P*.5f,s*(TRACK_HALF+11.f+(float)((hsh>>9)&3u)*2.f),&wx,&wz,&yaw);
                    object(e,a->pine,wx,GROUND_Y,wz,1.1f,1.1f,1.1f,0,0,0,-1);
                }
                /* sunlight through the trees: warm patches on the road */
                if(((hsh>>14)&3u)==0&&d<80.f){bend_place(w->bd,d,s*2.5f,&wx,&wz,&yaw);add_pool(w,wx,wz,3.f,2.2f,0xfff0b0,60);}
            }else{
                bend_place(w->bd,d,s*(TRACK_HALF+.5f),&wx,&wz,&yaw);
                float h=yaw*0.0174533f,lx=wx+sinf(h)*s*.6f,lz=wz-cosf(h)*s*.6f;
                object(e,a->cube,wx,GROUND_Y+1.6f,wz,.08f,1.6f,.08f,yaw,0,E3D_FLAT,0x9aa0a8);
                object(e,a->cube,(wx+lx)*.5f,GROUND_Y+3.2f,(wz+lz)*.5f,.10f,.06f,.45f,yaw,0,E3D_FLAT,0x9aa0a8);
                object(e,a->cube,lx,GROUND_Y+3.12f,lz,.12f,.05f,.18f,yaw,0,E3D_UNLIT,0xfff2c0);
                add_halo(w,lx,GROUND_Y+3.05f,lz,.9f,0xfff2c0,150);
                if(d<80.f){bend_place(w->bd,d,s*(TRACK_HALF-1.4f),&wx,&wz,&yaw);add_pool(w,wx,wz,3.f,2.6f,0xfff0c8,90);}
                if(((hsh>>(s>0?5:9))&3u)==0&&d>10.f){
                    bend_place(w->bd,d,s*(12.f+(float)((hsh>>13)&7u)),&wx,&wz,&yaw);
                    float bob=.12f*sinf(frame*.05f+gi);
                    object(e,a->buoy,wx,GROUND_Y-.2f+bob,wz,1,1,1,0,bob*20.f,0,-1);
                    if((frame/30u+gi)&1u)add_halo(w,wx,GROUND_Y+2.0f+bob,wz,.5f,0xff5040,200);
                }
            }
        }
    }
    /* the start line: two posts and a flashing banner */
    for(int lap=r->lap;lap<=r->lap+1;lap++){
        float d=lap*t->L-scam;
        if(d<.5f||d>DRAW_FAR)continue;
        for(int s=-1;s<=1;s+=2){
            bend_place(w->bd,d,s*(TRACK_HALF+.4f),&wx,&wz,&yaw);
            object(e,a->cube,wx,GROUND_Y+2.3f,wz,.25f,2.3f,.25f,yaw,0,E3D_FLAT,0xe8e8e8);
            add_halo(w,wx,GROUND_Y+4.6f,wz,1.2f,0xffffff,180);
        }
        bend_place(w->bd,d,0,&wx,&wz,&yaw);
        object(e,a->cube,wx,GROUND_Y+4.5f,wz,.2f,.45f,TRACK_HALF+.6f,yaw,0,E3D_UNLIT,(frame/15u)&1u?0xffffff:0x202020);
        if(d<70.f)add_pool(w,wx,wz,2.f,TRACK_HALF,0xffffff,90);
    }
    /* hoops, pads, pods and obstacles, this lap's and the start of the next */
    for(int pass=0;pass<2;pass++){
        float base=(r->lap+pass)*t->L;
        for(int i=pass?0:r->next>0?r->next-1:0;i<t->nit;i++){
            const item *it=&t->it[i];float d=base+it->s-scam;
            if(d>DRAW_FAR)break;
            if(d<.3f)continue;
            if(!pass&&i<MAX_ITEMS&&r->got[i]&&!attract)continue;
            bend_place(w->bd,d,it->lat,&wx,&wz,&yaw);
            if(it->kind==IT_RING){
                static const uint32_t base_c[THEMES]={0xffc23a,0xfff27a,0xff7ad0,0x46f0ff};
                uint32_t c=base_c[th];
                if(!pass&&i==r->next&&((frame/6u)&1u))c=0xffffff;
                object(e,d<40.f?a->ring:a->ring_far,wx,HOVER_Y+.1f,wz,1,1,1,yaw,(float)(frame*2u%360u),E3D_UNLIT|E3D_FLAT,(int32_t)c);
                if(d<45.f)add_halo(w,wx,HOVER_Y+1.4f,wz,.8f,c,110);
            }else if(it->kind==IT_PAD){
                uint32_t c=((frame/8u)&1u)?0x5ff4ff:0x2aa8ff;
                object(e,a->pad,wx,GROUND_Y+.03f,wz,1.4f,1,1.3f,yaw,0,E3D_UNLIT|E3D_FLOOR,(int32_t)c);
                if(d<70.f)add_pool(w,wx,wz,2.6f,2.f,c,150);
            }else if(it->kind==IT_POD){
                static const uint32_t rainbow[6]={0xff4040,0xffb030,0xfff040,0x40ff70,0x40c0ff,0xc060ff};
                uint32_t c=rainbow[(frame/5u+(unsigned)i)%6u];
                float bob=.2f*sinf(frame*.12f+i);
                object(e,a->pod,wx,HOVER_Y+.4f+bob,wz,.55f,.75f,.55f,yaw+(float)(frame*4u%360u),0,E3D_UNLIT|E3D_FLAT,(int32_t)c);
                add_halo(w,wx,HOVER_Y+.4f+bob,wz,1.1f,c,170);
                if(d<60.f)add_pool(w,wx,wz,1.6f,1.6f,c,110);
            }else{
                if(th==TH_OCEAN)object(e,a->buoy,wx,GROUND_Y,wz,1.2f,1.2f,1.2f,yaw,0,0,-1);
                else if(th==TH_TUNNEL){
                    object(e,a->cube,wx,GROUND_Y+.7f,wz,.3f,.7f,1.0f,yaw,0,E3D_FLAT,0x30101c);
                    object(e,a->cube,wx-.2f,GROUND_Y+1.3f,wz,.32f,.08f,1.02f,yaw,0,E3D_UNLIT,(frame/10u)&1u?0xff2050:0x801030);
                    add_halo(w,wx-.2f,GROUND_Y+1.3f,wz,1.f,0xff2050,(frame/10u)&1u?200:80);
                }else object(e,a->rock,wx,GROUND_Y+.45f,wz,1.2f,.95f,1.1f,yaw+(float)(i*37),0,E3D_FLAT,th==TH_FOREST?0x7a7a70:-1);
            }
        }
    }
    /* missiles and mines */
    for(int i=0;i<MAX_SHOTS;i++){
        const shot *p=&r->sh[i];if(!p->alive)continue;
        float d=p->s-scam;if(d<.3f||d>DRAW_FAR)continue;
        bend_place(w->bd,d,p->z,&wx,&wz,&yaw);
        if(p->kind==ITM_MISSILE){
            object(e,a->core,wx,HOVER_Y+.2f,wz,.5f,.16f,.16f,yaw,0,E3D_UNLIT,0xff5020);
            add_halo(w,wx-.4f,HOVER_Y+.2f,wz,1.0f,0xffa040,230);
            add_pool(w,wx,wz,1.4f,1.f,0xff8030,150);
        }else{
            object(e,a->core,wx,GROUND_Y+.25f,wz,.45f,.25f,.45f,0,0,E3D_FLAT,0x30303a);
            if((frame/8u)&1u)add_halo(w,wx,GROUND_Y+.55f,wz,.5f,0xff2020,230);
        }
    }
    /* the rivals: nearby ones in detail, far ones lighter */
    for(int i=0;i<r->nriv;i++){
        const rival *v=&r->rv[i];
        float d=v->s-scam;
        while(d>t->L*.5f)d-=t->L;
        while(d<-t->L*.5f)d+=t->L;
        if(d<4.5f||d>DRAW_FAR)continue;     /* not the ones between the camera and the player: they would fill the screen */
        draw_ship(w,d<30.f?a->rival_near[i]:a->rival_far[i],v->ship,d,v->z,v->vz,v->roll,v->spin_t,v->bubble_t,v->boost_t>0,v->speed,frame,false);
    }
    draw_ship(w,a->ship[r->ship],r->ship,SHIP_X,r->z,r->vz,r->roll,r->spin_t,r->bubble_t,r->boosting||r->boost_t>0,r->speed,frame,true);
}
/* Where a point of the camera's world lands on the screen (E3D's own view:
 * the camera pitched down, then the focal), and how far it is. */
static bool project(float camz,float x,float y,float z,float *sx,float *sy,float *depth){
    const float a=-CAM_PITCH*0.0174532925f,c=cosf(a),s=sinf(a);
    float X=x,Y=y-CAM_Y,Z=z-camz;
    float vx=c*X-s*Y,vy=s*X+c*Y;
    if(vx<.5f)return false;
    *sx=W*.5f+Z*F/vx;*sy=H*.5f-vy*F/vx;*depth=vx;return true;
}
/* Light seen through the air: each halo is added on top of the picture with
 * a soft falloff, so a lamp glows instead of being a dot. */
static void draw_halos(const world *w,uint16_t *px,int stride){
    for(int i=0;i<w->nhalo;i++){
        const halo *h=&w->hl[i];float sx,sy,dep;
        if(!project(w->camz,h->x,h->y,h->z,&sx,&sy,&dep))continue;
        float rp=h->r*F/dep;if(rp<1.5f)rp=1.5f;if(rp>26.f)rp=26.f;
        int str=(int)(h->str*fminf(1.f,30.f/dep+.35f));
        int x0=(int)(sx-rp),x1=(int)(sx+rp)+1,y0=(int)(sy-rp),y1=(int)(sy+rp)+1;
        x0=x0<0?0:x0;y0=y0<0?0:y0;x1=x1>W?W:x1;y1=y1>H?H:y1;
        float ir=1.f/(rp*rp);
        int pr=h->col>>11,pg=(h->col>>5)&63,pb=h->col&31;
        for(int y=y0;y<y1;y++){
            float dy=(y+.5f-sy);
            for(int x=x0;x<x1;x++){
                float dx=(x+.5f-sx),q=1.f-(dx*dx+dy*dy)*ir;if(q<=0)continue;
                int aa=(int)(str*q*q);
                uint16_t v=px[y*stride+x];
                int r=(v>>11)+((pr*aa)>>8),g=((v>>5)&63)+((pg*aa)>>8),b=(v&31)+((pb*aa)>>8);
                px[y*stride+x]=(uint16_t)(((r>31?31:r)<<11)|((g>63?63:g)<<5)|(b>31?31:b));
            }
        }
    }
}

/* ── Drawing in 2D ─────────────────────────────────────────────────────── */
static void rect(uint16_t *px,int stride,int x,int y,int w,int h,uint16_t c){
    int x0=x<0?0:x,y0=y<0?0:y,x1=x+w>W?W:x+w,y1=y+h>H?H:y+h;
    for(int yy=y0;yy<y1;yy++)for(int xx=x0;xx<x1;xx++)px[yy*stride+xx]=c;
}
static void dim(uint16_t *px,int stride,int x,int y,int w,int h){
    int x0=x<0?0:x,y0=y<0?0:y,x1=x+w>W?W:x+w,y1=y+h>H?H:y+h;
    for(int yy=y0;yy<y1;yy++)for(int xx=x0;xx<x1;xx++){uint16_t v=px[yy*stride+xx];px[yy*stride+xx]=(uint16_t)((v>>2)&0x39e7);}
}
static int text_w(const char *s,int sc){return (int)strlen(s)*6*sc-sc;}
static void text(uint16_t *px,int stride,int x,int y,const char *s,uint16_t c,int sc){
    e3d_text(px,stride,W,H,x+1,y+1,s,0x0000,sc);e3d_text(px,stride,W,H,x,y,s,c,sc);
}
static void text_c(uint16_t *px,int stride,int cx,int y,const char *s,uint16_t c,int sc){text(px,stride,cx-text_w(s,sc)/2,y,s,c,sc);}
static void fmt_time(char *b,size_t n,float t){
    if(t<=0){snprintf(b,n,"-:--.--");return;}
    int cs=(int)lrintf(t*100.f);snprintf(b,n,"%d:%02d.%02d",cs/6000,(cs/100)%60,cs%100);
}
static void bar(uint16_t *px,int stride,int x,int y,int w,int h,float f,uint16_t c){
    rect(px,stride,x,y,w,h,0x2104);rect(px,stride,x,y,(int)(w*clampf(f,0,1)),h,c);
}
/* ── Menus: rows of actions or settings, for fingers and pads alike ──── */
typedef struct {const char *label;int *val;int n;const char *const *names;} mrow;
typedef struct {int sel,n;int x,y,w,rh;} menu;
static void menu_layout(menu *m,int n,int x,int y,int w){m->n=n;m->x=x;m->y=y;m->w=w;m->rh=19;if(m->sel>=n)m->sel=n-1;if(m->sel<0)m->sel=0;}
static void menu_draw(uint16_t *px,int stride,const menu *m,const mrow *rows,unsigned frame){
    dim(px,stride,m->x-6,m->y-6,m->w+12,m->n*m->rh+10);
    for(int i=0;i<m->n;i++){
        int y=m->y+i*m->rh;bool s=i==m->sel;
        if(s)rect(px,stride,m->x,y-2,m->w,m->rh-3,(frame/10u)&1u?0x6200:0x7a40);
        uint16_t c=s?0xffff:0xbdf7;
        if(rows[i].val){
            text(px,stride,m->x+6,y+2,rows[i].label,c,1);
            const char *v=rows[i].names[*rows[i].val];
            int vx=m->x+m->w-16-text_w(v,1);
            text(px,stride,vx,y+2,v,0xffe0,1);
            text(px,stride,vx-14,y+2,"-",s?0xffe0:0x8410,1);text(px,stride,m->x+m->w-6,y+2,"+",s?0xffe0:0x8410,1);
        }else text_c(px,stride,m->x+m->w/2,y+2,rows[i].label,c,1);
    }
}
typedef struct {bool up,down,left,right,ok,back,pause,tap,use;int tx,ty;float steer;bool boost,touching;} actions;
/* -1 nothing, else the row chosen; settings change in place */
static int menu_input(menu *m,const mrow *rows,const actions *a){
    if(a->up){m->sel=(m->sel+m->n-1)%m->n;snd_move();}
    if(a->down){m->sel=(m->sel+1)%m->n;snd_move();}
    const mrow *r=&rows[m->sel];
    if(r->val&&(a->left||a->right)){*r->val=(*r->val+(a->right?1:r->n-1))%r->n;snd_move();return -2;}
    if(a->ok&&!r->val){snd_choose();return m->sel;}
    if(a->ok&&r->val){*r->val=(*r->val+1)%r->n;snd_move();return -2;}
    if(a->tap){
        for(int i=0;i<m->n;i++){
            int y=m->y+i*m->rh-3;
            if(a->tx>=m->x-6&&a->tx<m->x+m->w+6&&a->ty>=y&&a->ty<y+m->rh){
                m->sel=i;
                if(rows[i].val){*rows[i].val=(*rows[i].val+(a->tx<m->x+m->w/2?rows[i].n-1:1))%rows[i].n;snd_move();return -2;}
                snd_choose();return i;
            }
        }
    }
    return -1;
}

static void minimap(uint16_t *px,int stride,const track *t,const race *r,int x0,int y0,int mw,int mh,unsigned frame){
    float sx=(t->maxx-t->minx),sy=(t->maxy-t->miny);float sc=fminf((mw-4)/fmaxf(sx,1.f),(mh-4)/fmaxf(sy,1.f));
    dim(px,stride,x0,y0,mw,mh);
    #define MAPX(i) (x0+2+(int)((t->mx[i]-t->minx)*sc))
    #define MAPY(i) (y0+2+(int)((t->my[i]-t->miny)*sc))
    for(int i=0;i<t->n;i+=3){int x=MAPX(i),y=MAPY(i);if(x>=0&&x<W&&y>=0&&y<H)px[y*stride+x]=0xbdf7;}
    rect(px,stride,MAPX(0)-1,MAPY(0)-1,3,3,0xffff);
    for(int k=0;k<r->nriv;k++){
        float s=fmodf(r->rv[k].s,t->L);if(s<0)s+=t->L;int i=(int)s%t->n;uint32_t c=rival_paint[k];
        rect(px,stride,MAPX(i)-1,MAPY(i)-1,3,3,rgb((int)(c>>16)&255,(int)(c>>8)&255,(int)c&255));
    }
    float s=fmodf(r->s,t->L);if(s<0)s+=t->L;int i=(int)s%t->n;
    rect(px,stride,MAPX(i)-2,MAPY(i)-2,5,5,(frame/8u)&1u?0xf4a6:0xffe0);
    #undef MAPX
    #undef MAPY
}

/* ── Input ─────────────────────────────────────────────────────────────── */
#define ITEM_BOX_X 4
#define ITEM_BOX_Y 54
#define ITEM_BOX_W 62
#define ITEM_BOX_H 20
#ifndef SCARAB_HOST
typedef struct {uint32_t prev;int ntouch;bool keys[10];} input_state;
static bool key_edge(input_state *s,int slot,uint16_t usage){
    bool d=papp_input_key_down(usage),e=d&&!s->keys[slot];s->keys[slot]=d;return e;
}
static actions read_input(papp_surface_t *surf,input_state *s){
    actions a={0};papp_gamepad_t pad={0};uint32_t b=0;
    if(papp_input_gamepad(0,&pad)){
        b=pad.buttons;
        if(abs(pad.lx)>3500)a.steer=clampf(pad.lx/32767.f,-1.f,1.f);
        b|=(pad.ly<-20000?PAPP_BTN_UP:0u)|(pad.ly>20000?PAPP_BTN_DOWN:0u);
        b|=(pad.lx<-20000?PAPP_BTN_LEFT:0u)|(pad.lx>20000?PAPP_BTN_RIGHT:0u);
        a.boost=(b&(PAPP_BTN_B|PAPP_BTN_R2|PAPP_BTN_R1))||pad.rt>20000;
    }
    uint32_t pr=b&~s->prev;s->prev=b;
    if(b&PAPP_BTN_LEFT)a.steer=-1.f;
    if(b&PAPP_BTN_RIGHT)a.steer=1.f;
    a.up=pr&PAPP_BTN_UP;a.down=pr&PAPP_BTN_DOWN;a.left=pr&PAPP_BTN_LEFT;a.right=pr&PAPP_BTN_RIGHT;
    a.ok=pr&PAPP_BTN_A;a.back=pr&PAPP_BTN_B;a.pause=pr&(PAPP_BTN_START|PAPP_BTN_SELECT);
    a.use=pr&(PAPP_BTN_A|PAPP_BTN_X|PAPP_BTN_Y|PAPP_BTN_L1);
    if(papp_input_key_down(0x50))a.steer=-1.f;
    if(papp_input_key_down(0x4f))a.steer=1.f;
    if(papp_input_key_down(0x2c))a.boost=true;
    a.up|=key_edge(s,0,0x52);a.down|=key_edge(s,1,0x51);a.left|=key_edge(s,2,0x50);a.right|=key_edge(s,3,0x4f);
    a.ok|=key_edge(s,4,0x28);a.back|=key_edge(s,5,0x29);a.pause|=key_edge(s,6,0x29)|key_edge(s,7,0x13);
    a.use|=key_edge(s,8,0x1b)|key_edge(s,9,0xe0);           /* X or left Ctrl */
    papp_touch_point_t tp[3];int n=papp_disp_touch(surf,tp,3);
    if(n>0&&s->ntouch==0){a.tap=true;a.tx=tp[0].x;a.ty=tp[0].y;}
    for(int i=0;i<n&&i<3;i++){
        a.touching=true;
        int x=tp[i].x,y=tp[i].y;
        if(x>=ITEM_BOX_X&&x<ITEM_BOX_X+ITEM_BOX_W+6&&y>=ITEM_BOX_Y-4&&y<ITEM_BOX_Y+ITEM_BOX_H+6)continue;  /* the item box */
        if(x<W*.38f)a.steer=-clampf((W*.38f-x)/(W*.25f)+.35f,0,1);
        else if(x>W*.62f)a.steer=clampf((x-W*.62f)/(W*.25f)+.35f,0,1);
        else a.boost=true;
    }
    if(a.tap&&a.tx>=ITEM_BOX_X&&a.tx<ITEM_BOX_X+ITEM_BOX_W+6&&a.ty>=ITEM_BOX_Y-4&&a.ty<ITEM_BOX_Y+ITEM_BOX_H+6)a.use=true;
    s->ntouch=n>0?n:0;
    return a;
}
#endif

/* ── The game ──────────────────────────────────────────────────────────── */
enum {ST_TITLE,ST_COUNT,ST_RACE,ST_PAUSE,ST_RESULT,ST_CHAMP};
static const char *const ship_names[SHIPS]={"SCARAB X-9","LANCE R-3","BASTION K-7"};
static const char *const track_names[TRACKS]={"CANYON","FORET","OCEAN","TUNNEL NEON"};
static const char *const lap_names[LAP_CHOICES]={"3","4"};
static const char *const onoff[2]={"NON","OUI"};
static const char *const mode_names[MODES]={"COURSE","CHAMPIONNAT","CHRONO"};
static const int place_points[RACERS]={10,8,6,4,2,1};
typedef struct {
    int state;float count_t,msg_t;char msg[32];
    race r;bool new_record;int result_sel;
    save_data save;const char *save_path;
    menu m;int track_loaded,last_count,race_no;
    /* the championship: which round, and everyone's points (0 the player) */
    int champ_round,champ_pts[RACERS],gained[RACERS],order[RACERS];bool in_champ;
} game;
static int game_track(const game *g){return g->in_champ?g->champ_round:g->save.track;}
static void game_start_race(game *g,world *w){
    int tr=game_track(g);
    track_build(w->t,tr);g->track_loaded=tr;world_theme(w);
    int nriv=g->save.mode==MODE_SOLO&&!g->in_champ?0:RIVALS;
    race_reset(&g->r,w->t,g->save.ship,lap_counts[g->save.laps_i],nriv,0x9e3779b9u*(uint32_t)(++g->race_no)+(uint32_t)tr);
    g->state=ST_COUNT;g->count_t=3.6f;g->last_count=4;g->msg_t=0;g->new_record=false;
    snd_theme(w->t->theme);
}
static void game_title(game *g,world *w){
    g->in_champ=false;
    if(g->track_loaded!=g->save.track){track_build(w->t,g->save.track);g->track_loaded=g->save.track;}
    world_theme(w);
    race_reset(&g->r,w->t,g->save.ship,99,g->save.mode==MODE_SOLO?0:RIVALS,7u);
    g->r.started=true;g->r.speed=20.f;g->r.s=10.f;
    for(int i=0;i<g->r.nriv;i++){g->r.rv[i].s=14.f+i*9.f;g->r.rv[i].speed=20.f;}
    g->state=ST_TITLE;g->m.sel=0;snd_theme(w->t->theme);
}
/* Everyone's finishing order: the player is -1, the rivals 0..4. */
static void race_order(const race *r,int *order){
    int n=0;float key[RACERS];
    for(int i=-1;i<r->nriv;i++){
        float k;
        if(i<0)k=r->dead?1e9f:r->finish;
        else k=r->rv[i].finish;
        int j=n++;
        while(j>0&&key[j-1]>k){key[j]=key[j-1];order[j]=order[j-1];j--;}
        key[j]=k;order[j]=i;
    }
}
static void game_finish(game *g,world *w){
    int t=game_track(g),l=g->save.laps_i;race *r=&g->r;
    if(r->nriv)race_settle(r,w->t);
    race_order(r,g->order);
    int place=1;for(int i=0;i<r->nriv+1;i++)if(g->order[i]==-1)place=i+1;
    r->place=place;
    g->new_record=false;
    if(!r->dead){
        if(g->save.best_time[t][l]<=0||r->finish<g->save.best_time[t][l]){g->save.best_time[t][l]=r->finish;g->new_record=true;}
        if(g->save.best_lap[t][l]<=0||(r->best_lap>0&&r->best_lap<g->save.best_lap[t][l]))g->save.best_lap[t][l]=r->best_lap;
        if(r->score>g->save.best_score[t][l]){g->save.best_score[t][l]=r->score;g->new_record=true;}
        if(r->nriv&&(g->save.best_place[t][l]==0||place<g->save.best_place[t][l]))g->save.best_place[t][l]=place;
    }
    memset(g->gained,0,sizeof g->gained);
    if(g->in_champ)for(int i=0;i<RACERS;i++){int who=g->order[i]+1;int p=place_points[i];if(who==0&&r->dead)p=0;g->gained[who]=p;g->champ_pts[who]+=p;}
    if(g->save_path)save_write(&g->save,g->save_path);
    g->state=ST_RESULT;g->m.sel=0;
    if(r->dead)snd_fail();else if(place==1||g->new_record)snd_fanfare();else snd_lap();
}
static void say(game *g,const char *s,float t){snprintf(g->msg,sizeof g->msg,"%s",s);g->msg_t=t;}
static void game_events(game *g){
    race *r=&g->r;unsigned ev=r->events;r->events=0;
    if(ev&EV_RING)snd_ring(r->chain);
    if(ev&EV_PAD){snd_pad();say(g,"TURBO",.8f);}
    if(ev&EV_ROCK)snd_crash();
    if(ev&EV_WALL)snd_wall();
    if(ev&EV_POD){snd_pod();char b[32];snprintf(b,sizeof b,"%s",item_names[r->item]);say(g,b,1.f);}
    if(ev&EV_FIRE)snd_fire();
    if(ev&EV_BOOM)snd_boom();
    if(ev&EV_HIT)say(g,"TOUCHE",1.f);
    if(ev&EV_SHIELD){snd_shield();say(g,"BOUCLIER",.8f);}
    if(ev&EV_BUMP)snd_wall();
    if(ev&EV_PASS){snd_pass();char b[32];snprintf(b,sizeof b,"%dE  +50",r->place);if(r->place==1)snprintf(b,sizeof b,"EN TETE");say(g,b,1.f);}
    if((ev&EV_LAP)&&!(ev&EV_FINISH)){
        snd_lap();
        if(ev&EV_BEST)say(g,"MEILLEUR TOUR",1.6f);
        else if(r->lap==r->laps-1)say(g,"DERNIER TOUR",1.6f);
        else{char b[32];snprintf(b,sizeof b,"TOUR %d",r->lap+1);say(g,b,1.4f);}
    }
}
static void hud(uint16_t *px,int stride,const game *g,const track *t,unsigned frame){
    const race *r=&g->r;const ship_kind *k=&ship_kinds[r->ship];char b[48];
    rect(px,stride,0,0,W,20,0x18e3);
    snprintf(b,sizeof b,"TOUR %d/%d",r->lap+1>r->laps?r->laps:(r->lap<0?1:r->lap+1),r->laps);text(px,stride,6,6,b,0xffff,1);
    fmt_time(b,sizeof b,r->time>0?r->time:1e-4f);text_c(px,stride,W/2,3,b,0xffff,2);
    char bl[16];fmt_time(bl,sizeof bl,r->best_lap);snprintf(b,sizeof b,"MEILL. %s",bl);text(px,stride,W/2+56,6,b,0xbdf7,1);
    rect(px,stride,W-26,2,22,16,0x4208);rect(px,stride,W-20,5,3,10,0xffff);rect(px,stride,W-13,5,3,10,0xffff);
    if(r->nriv){
        snprintf(b,sizeof b,"%d",r->place);text(px,stride,6,24,b,r->place==1?0xffe0:0xffff,3);
        snprintf(b,sizeof b,"/%d",r->nriv+1);text(px,stride,6+text_w(b,1)+14,36,b,0xbdf7,1);
    }
    /* the item box: touch it, or A / X / Y / L1, or X / Ctrl, to use what is in it */
    dim(px,stride,ITEM_BOX_X,ITEM_BOX_Y,ITEM_BOX_W,ITEM_BOX_H);
    rect(px,stride,ITEM_BOX_X,ITEM_BOX_Y,ITEM_BOX_W,1,0x8410);rect(px,stride,ITEM_BOX_X,ITEM_BOX_Y+ITEM_BOX_H-1,ITEM_BOX_W,1,0x8410);
    if(r->item){
        static const uint16_t ic[ITEMS]={0,0xfd20,0x07ff,0xf800,0xf81f,0xffe0};
        text_c(px,stride,ITEM_BOX_X+ITEM_BOX_W/2,ITEM_BOX_Y+7,item_names[r->item],(frame/10u)&1u?ic[r->item]:0xffff,1);
    }else text_c(px,stride,ITEM_BOX_X+ITEM_BOX_W/2,ITEM_BOX_Y+7,"-",0x632c,1);
    if(r->magnet_t>0)text(px,stride,ITEM_BOX_X,ITEM_BOX_Y+ITEM_BOX_H+4,"AIMANT",0xffe0,1);
    minimap(px,stride,t,r,W-66,24,60,46,frame);
    rect(px,stride,0,H-26,W,26,0x18e3);
    text(px,stride,6,H-23,"BOUCLIER",0xffff,1);bar(px,stride,6,H-12,W/5,7,r->shield/k->shield,r->shield<k->shield*.3f&&((frame/6u)&1u)?0xf800:0xcde3);
    text(px,stride,W-W/5-6,H-23,"TURBO",0xffff,1);bar(px,stride,W-W/5-6,H-12,W/5,7,r->energy/k->boost,0xfac0);
    snprintf(b,sizeof b,"%03d KM/H",(int)(r->speed*13.f));text_c(px,stride,W/2,H-23,b,0xffff,1);
    snprintf(b,sizeof b,"SCORE %05d  %d/%d",r->score,r->rings,r->ring_total);text_c(px,stride,W/2,H-12,b,0xbdf7,1);
    bool racing=g->state==ST_RACE||g->state==ST_COUNT||g->state==ST_PAUSE;
    if(racing&&r->popup_t>0){
        snprintf(b,sizeof b,r->popup_mul>1?"+%d  X%d":"+%d",r->popup_pts,r->popup_mul);
        text_c(px,stride,W/2,42-(int)((1.f-r->popup_t)*10.f),b,0xffe0,2);
    }
    if(racing&&g->msg_t>0)text_c(px,stride,W/2,64,g->msg,0xf4a6,2);
    if(r->offroad>.5f&&((frame/10u)&1u))text_c(px,stride,W/2,H-46,"HORS PISTE",0xfd20,1);
    if(r->flash>0){uint16_t c=0xf800;rect(px,stride,0,20,W,3,c);rect(px,stride,0,H-29,W,3,c);rect(px,stride,0,20,3,H-49,c);rect(px,stride,W-3,20,3,H-49,c);}
}
static void stat_bars(uint16_t *px,int stride,int x,int y,int ship){
    const ship_kind *k=&ship_kinds[ship];
    static const char *lab[4]={"VITESSE","ACCEL","TENUE","BOUCLIER"};
    float v[4]={(k->top-26.f)/12.f,(k->accel-2.f)/1.6f,(k->grip-6.f)/4.6f,k->shield/150.f};
    for(int i=0;i<4;i++){text(px,stride,x,y+i*12,lab[i],0xbdf7,1);bar(px,stride,x+56,y+i*12+1,56,6,v[i],0x07ff);}
    text(px,stride,x,y+50,k->role,0xffe0,1);
}
static const char *racer_name(int i){return i<0?"TOI":rival_names[i];}
static uint16_t racer_col(int i){if(i<0)return 0xffe0;uint32_t c=rival_paint[i];return rgb((int)(c>>16)&255,(int)(c>>8)&255,(int)c&255);}

/* ── One frame of the game ─────────────────────────────────────────────── */
static int g_quit;   /* set when the player chooses to leave */
static void game_frame(game *g,world *w,const actions *a,float dt,uint16_t *px,int stride,unsigned frame){
    race *r=&g->r;const track *t=w->t;
    g->msg_t=fmaxf(0.f,g->msg_t-dt);
    int ticks=(int)lrintf(dt/STEP);if(ticks<1)ticks=1;if(ticks>12)ticks=12;
    if(g->state==ST_TITLE){
        for(int i=0;i<ticks;i++){race_tick(r,t,autopilot(r,t));}
        r->events=0;r->shield=ship_kinds[r->ship].shield;r->done=false;r->dead=false;r->lap=r->lap>50?0:r->lap;
    }else if(g->state==ST_COUNT){
        g->count_t-=dt;int c=(int)ceilf(g->count_t-.6f);
        if(c!=g->last_count&&c>=0){g->last_count=c;snd_beep(c==0);}
        for(int i=0;i<ticks;i++){rivals_tick(r,t);}
        if(g->count_t<=.6f&&!r->started){r->started=true;g->state=ST_RACE;say(g,"GO",.8f);}
    }else if(g->state==ST_RACE){
        controls c={a->steer,a->boost,a->use};
        for(int i=0;i<ticks;i++){race_tick(r,t,c);c.use=false;}
        game_events(g);
        if(r->done)game_finish(g,w);
        else if(a->pause||(a->tap&&a->tx>W-34&&a->ty<24)){g->state=ST_PAUSE;g->m.sel=0;snd_choose();}
    }else if(g->state==ST_RESULT||g->state==ST_CHAMP){
        for(int i=0;i<ticks;i++){r->speed=fmaxf(0.f,r->speed-.15f);r->s+=r->speed*STEP;rivals_tick(r,t);}
    }
    const ship_kind *k=&ship_kinds[r->ship];
    bool live=g->state==ST_RACE||g->state==ST_COUNT||g->state==ST_TITLE;
    float sp=r->speed/k->top;
    snd_engine(live?110.f+sp*240.f+(r->boosting?60.f:0.f):60.f,live?(g->state==ST_TITLE?.25f:.55f):0.f,
               (r->boosting||r->boost_t>0)&&live?.55f:.08f*sp,live?r->offroad*.7f:0.f);
    g_syn.music_on=g->save.music;g_syn.sound_on=g->save.sound;
    e3d_begin(w->e,px,stride);
    render_world(w,r,frame,g->state==ST_TITLE);
    e3d_end(w->e);
    draw_halos(w,px,stride);
    char b[64];
    if(g->state==ST_TITLE){
        rect(px,stride,0,0,W,30,0x18e3);
        text_c(px,stride,W/2,6,"SCARAB X-9",0xf4a6,3);
        static mrow rows[8];
        rows[0]=(mrow){"JOUER",0,0,0};
        rows[1]=(mrow){"MODE",&g->save.mode,MODES,mode_names};
        rows[2]=(mrow){"VAISSEAU",&g->save.ship,SHIPS,ship_names};
        rows[3]=(mrow){"CIRCUIT",&g->save.track,TRACKS,track_names};
        rows[4]=(mrow){"TOURS",&g->save.laps_i,LAP_CHOICES,lap_names};
        rows[5]=(mrow){"MUSIQUE",&g->save.music,2,onoff};
        rows[6]=(mrow){"SONS",&g->save.sound,2,onoff};
        rows[7]=(mrow){"QUITTER",0,0,0};
        menu_layout(&g->m,8,12,40,156);
        int c=menu_input(&g->m,rows,a);
        if(c==-2){
            if(g->save_path)save_write(&g->save,g->save_path);
            if(g->track_loaded!=g->save.track||r->ship!=g->save.ship||(r->nriv==0)!=(g->save.mode==MODE_SOLO)){int keep=g->m.sel;game_title(g,w);g->m.sel=keep;}
        }
        if(c==0){
            if(g->save_path)save_write(&g->save,g->save_path);
            if(g->save.mode==MODE_CHAMP){g->in_champ=true;g->champ_round=0;memset(g->champ_pts,0,sizeof g->champ_pts);}
            game_start_race(g,w);
        }
        if(c==7)g_quit=1;
        if(a->back)g->m.sel=7;          /* B or Escape points at QUITTER; it never leaves by itself */
        if(g->state==ST_TITLE){
            menu_draw(px,stride,&g->m,rows,frame);
            int ix=W-128;dim(px,stride,ix-6,40,128,142);
            text(px,stride,ix,44,ship_names[g->save.ship],0xffff,1);
            stat_bars(px,stride,ix,58,g->save.ship);
            int tl=g->save.track,ll=g->save.laps_i;
            if(g->save.mode==MODE_CHAMP){
                text(px,stride,ix,120,"4 CIRCUITS",0xffe0,1);
                snprintf(b,sizeof b,"RECORD %d PTS",g->save.champ_best);text(px,stride,ix,132,b,0xbdf7,1);
                snprintf(b,sizeof b,"TITRES %d",g->save.champ_wins);text(px,stride,ix,144,b,0xbdf7,1);
            }else{
                text(px,stride,ix,120,"RECORDS",0xffe0,1);
                fmt_time(b,sizeof b,g->save.best_time[tl][ll]);char bb[64];snprintf(bb,sizeof bb,"TEMPS %s",b);text(px,stride,ix,132,bb,0xbdf7,1);
                fmt_time(b,sizeof b,g->save.best_lap[tl][ll]);snprintf(bb,sizeof bb,"TOUR  %s",b);text(px,stride,ix,144,bb,0xbdf7,1);
                snprintf(bb,sizeof bb,"SCORE %d",g->save.best_score[tl][ll]);text(px,stride,ix,156,bb,0xbdf7,1);
                if(g->save.best_place[tl][ll]){snprintf(bb,sizeof bb,"PLACE %dE",g->save.best_place[tl][ll]);text(px,stride,ix,168,bb,0xbdf7,1);}
            }
            rect(px,stride,0,H-16,W,16,0x18e3);
            text_c(px,stride,W/2,H-12,"TOUCHE UNE LIGNE  -  OU + POUR CHANGER",0x8410,1);
        }
        return;
    }
    hud(px,stride,g,t,frame);
    if(g->state==ST_COUNT){
        int c=(int)ceilf(g->count_t-.6f);
        if(c>0){snprintf(b,sizeof b,"%d",c);text_c(px,stride,W/2,H/2-30,b,0xffe0,6);}
        if(g->in_champ){snprintf(b,sizeof b,"MANCHE %d/4  %s",g->champ_round+1,track_names[game_track(g)]);text_c(px,stride,W/2,H/2+22,b,0xffff,2);}
        else text_c(px,stride,W/2,H/2+22,track_names[game_track(g)],0xffff,2);
    }
    if(g->state==ST_PAUSE){
        static mrow rows[5];
        rows[0]=(mrow){"REPRENDRE",0,0,0};rows[1]=(mrow){"RECOMMENCER",0,0,0};
        rows[2]=(mrow){"MUSIQUE",&g->save.music,2,onoff};rows[3]=(mrow){"MENU PRINCIPAL",0,0,0};rows[4]=(mrow){"QUITTER LE JEU",0,0,0};
        text_c(px,stride,W/2,48,"PAUSE",0xffff,2);
        menu_layout(&g->m,5,W/2-90,72,180);
        int c=menu_input(&g->m,rows,a);
        if(c==-2&&g->save_path)save_write(&g->save,g->save_path);
        if(c==0||a->back||a->pause)g->state=ST_RACE;
        if(c==1)game_start_race(g,w);
        if(c==3)game_title(g,w);
        if(c==4)g_quit=1;
        if(g->state==ST_PAUSE)menu_draw(px,stride,&g->m,rows,frame);
    }
    if(g->state==ST_RESULT){
        dim(px,stride,W/2-130,24,260,H-52);
        if(r->dead)text_c(px,stride,W/2,28,"VAISSEAU DETRUIT",0xf800,2);
        else if(r->nriv){snprintf(b,sizeof b,r->place==1?"VICTOIRE":"%dE PLACE",r->place);text_c(px,stride,W/2,28,b,r->place==1?0xffe0:0xf4a6,2);}
        else text_c(px,stride,W/2,28,"ARRIVEE",0xf4a6,2);
        int y=50;
        if(r->nriv){
            for(int i=0;i<r->nriv+1;i++){
                int who=g->order[i];char tb[16];
                float ft=who<0?(r->dead?0.f:r->finish):r->rv[who].finish;fmt_time(tb,sizeof tb,ft);
                if(g->in_champ)snprintf(b,sizeof b,"%d %-6s %s  +%d",i+1,racer_name(who),tb,g->gained[who+1]);
                else snprintf(b,sizeof b,"%d  %-6s  %s",i+1,racer_name(who),tb);
                text_c(px,stride,W/2,y,b,racer_col(who),1);y+=10;
            }
            y+=2;
        }else{
            for(int i=0;i<r->laps&&i<MAX_LAPS;i++){
                char tb[16];fmt_time(tb,sizeof tb,i<r->lap?r->lap_time[i]:0.f);
                snprintf(b,sizeof b,"TOUR %d   %s",i+1,tb);
                text_c(px,stride,W/2,y,b,(r->lap_time[i]>0&&r->lap_time[i]==r->best_lap)?0xffe0:0xffff,1);y+=10;
            }
        }
        snprintf(b,sizeof b,"SCORE %d   CERCEAUX %d/%d",r->score,r->rings,r->ring_total);text_c(px,stride,W/2,y+2,b,0xbdf7,1);y+=14;
        if(g->new_record&&((frame/12u)&1u))text_c(px,stride,W/2,y,"NOUVEAU RECORD",0xffe0,1);
        static mrow rows[2];
        bool more=g->in_champ&&g->champ_round<TRACKS-1;
        rows[0]=(mrow){g->in_champ?(more?"MANCHE SUIVANTE":"CLASSEMENT"):"REJOUER",0,0,0};rows[1]=(mrow){"MENU PRINCIPAL",0,0,0};
        menu_layout(&g->m,2,W/2-80,H-66,160);
        int c=menu_input(&g->m,rows,a);
        if(c==0){
            if(g->in_champ&&more){g->champ_round++;game_start_race(g,w);}
            else if(g->in_champ){
                g->state=ST_CHAMP;g->m.sel=0;
                bool won=true;for(int i=1;i<RACERS;i++)if(g->champ_pts[i]>g->champ_pts[0])won=false;
                if(g->champ_pts[0]>g->save.champ_best)g->save.champ_best=g->champ_pts[0];
                if(won)g->save.champ_wins++;
                if(g->save_path)save_write(&g->save,g->save_path);
                if(won)snd_fanfare();
            }else game_start_race(g,w);
        }
        if(c==1||a->back)game_title(g,w);
        if(g->state!=ST_RESULT)return;      /* one press, one screen */
        menu_draw(px,stride,&g->m,rows,frame);
    }
    if(g->state==ST_CHAMP){
        dim(px,stride,W/2-120,24,240,H-52);
        int idx[RACERS];for(int i=0;i<RACERS;i++)idx[i]=i;
        for(int i=1;i<RACERS;i++){int v=idx[i],j=i;while(j>0&&g->champ_pts[idx[j-1]]<g->champ_pts[v]){idx[j]=idx[j-1];j--;}idx[j]=v;}
        text_c(px,stride,W/2,28,idx[0]==0?"CHAMPION":"CHAMPIONNAT",idx[0]==0?0xffe0:0xf4a6,2);
        for(int i=0;i<RACERS;i++){
            int who=idx[i]-1;snprintf(b,sizeof b,"%d  %-6s  %2d PTS",i+1,racer_name(who),g->champ_pts[idx[i]]);
            text_c(px,stride,W/2,52+i*12,b,racer_col(who),1);
        }
        static mrow rows[1];rows[0]=(mrow){"MENU PRINCIPAL",0,0,0};
        menu_layout(&g->m,1,W/2-80,H-50,160);
        int c=menu_input(&g->m,rows,a);
        if(c==0||a->back)game_title(g,w);
        if(g->state==ST_CHAMP)menu_draw(px,stride,&g->m,rows,frame);
    }
}

#ifdef SCARAB_HOST
/* ── Host test: the rules, the rivals, the items, the meshes, the sound,
 * the save, the menus and real frames ─────────────────────────────────── */
static bool snapshot(const char *dir,const char *name,const uint16_t *px,int stride){
    if(!dir)return true;
    char path[512];snprintf(path,sizeof path,"%s/%s.ppm",dir,name);
    FILE *f=fopen(path,"wb");if(!f)return false;
    fprintf(f,"P6\n%d %d\n255\n",W,H);
    for(int y=0;y<H;y++)for(int x=0;x<W;x++){
        uint16_t c=px[y*stride+x];
        unsigned char o[3]={(unsigned char)((c>>11)*255/31),(unsigned char)(((c>>5)&63)*255/63),(unsigned char)((c&31)*255/31)};
        fwrite(o,1,3,f);
    }
    return fclose(f)==0;
}
#define CHECK(c,code,...) do{if(!(c)){printf("FAIL %d: ",code);printf(__VA_ARGS__);printf("\n");return code;}}while(0)
static void drive(race *r,const track *t,int max_ticks){
    for(int i=0;i<max_ticks&&!r->done;i++){r->started=true;race_tick(r,t,autopilot(r,t));r->events=0;}
}
int main(int argc,char **argv){
    const char *dir=argc>1?argv[1]:NULL;
    static track trk;static landscape land;static bend bd;static background_ctx ctx;
    static assets a;CHECK(assets_open(&a),1,"meshes");
    for(int i=0;i<SHIPS;i++)CHECK(!a.ship[i]->open,2,"ship %d is not closed",i);
    printf("  ship triangles: player %d %d %d, rival near %d far %d\n",a.ship[0]->ntris,a.ship[1]->ntris,a.ship[2]->ntris,a.rival_near[0]->ntris,a.rival_far[0]->ntris);
    /* alone: every circuit, every ship, 3 laps on the autopilot */
    for(int t=0;t<TRACKS;t++){
        track_build(&trk,t);
        int rings=0,pods=0;for(int i=0;i<trk.nit;i++){rings+=trk.it[i].kind==IT_RING;pods+=trk.it[i].kind==IT_POD;}
        CHECK(fabsf(fabsf(trk.head[trk.n])-6.28318530718f)<1e-3f,3,"track %d turns %.3f",t,(double)trk.head[trk.n]);
        CHECK(rings>=20&&pods==6,4,"track %d has %d rings and %d pods",t,rings,pods);
        for(int sh=0;sh<SHIPS;sh++){
            race r;race_reset(&r,&trk,sh,3,0,1u);drive(&r,&trk,120*400);
            printf("  solo  %-12s %-12s %6.1fs  rings %3d/%3d  shield %3.0f\n",track_names[t],ship_names[sh],(double)r.time,r.rings,r.ring_total,(double)r.shield);
            CHECK(r.done&&!r.dead&&r.lap==3,5,"track %d ship %d did not finish",t,sh);
            CHECK(r.rings*2>=r.ring_total,6,"track %d ship %d took %d of %d rings",t,sh,r.rings,r.ring_total);
        }
    }
    /* against the rivals: everyone finishes, the times are close, the places make sense */
    for(int t=0;t<TRACKS;t++){
        track_build(&trk,t);
        static race r;race_reset(&r,&trk,0,3,RIVALS,11u+t);drive(&r,&trk,120*500);
        CHECK(r.done&&!r.dead,21,"track %d: the player did not finish against the rivals",t);
        race_settle(&r,&trk);int order[RACERS];race_order(&r,order);
        float slowest=0;for(int i=0;i<RIVALS;i++){CHECK(r.rv[i].done,22,"rival %d did not finish",i);slowest=fmaxf(slowest,r.rv[i].finish);}
        float fastest=1e9f;for(int i=0;i<RIVALS;i++)fastest=fminf(fastest,r.rv[i].finish);
        printf("  race  %-12s you %6.1fs place %d   rivals %6.1f..%6.1fs\n",track_names[t],(double)r.finish,r.place,(double)fastest,(double)slowest);
        CHECK(r.place>=1&&r.place<=RACERS,23,"place %d",r.place);
        CHECK(fastest>r.finish*.75f&&slowest<r.finish*1.5f,24,"rivals not in the same race: %.1f..%.1f against %.1f",(double)fastest,(double)slowest,(double)r.finish);
    }
    /* items: a pod gives something, a missile finds the ship ahead, a mine stops the one behind */
    track_build(&trk,0);
    {static race r;race_reset(&r,&trk,0,3,RIVALS,5u);r.started=true;
     int pi=-1;for(int i=0;i<trk.nit;i++)if(trk.it[i].kind==IT_POD){pi=i;break;}
     r.s=trk.it[pi].s-.01f;r.z=trk.it[pi].lat;r.next=pi;r.speed=20.f;for(int i=0;i<RIVALS;i++)r.rv[i].s=-500.f;
     race_tick(&r,&trk,(controls){0});CHECK(r.item!=0&&(r.events&EV_POD),30,"pod gave nothing");
     race_reset(&r,&trk,0,3,RIVALS,5u);r.started=true;r.s=100.f;r.z=0;r.speed=25.f;
     for(int i=0;i<RIVALS;i++){r.rv[i].s=-500.f;r.rv[i].speed=0;}
     r.rv[2].s=130.f;r.rv[2].z=1.f;r.rv[2].speed=10.f;r.item=ITM_MISSILE;
     race_tick(&r,&trk,(controls){.use=true});
     for(int i=0;i<120&&r.rv[2].spin_t<=0;i++)race_tick(&r,&trk,(controls){0});
     CHECK(r.rv[2].spin_t>0,31,"the missile missed the ship ahead");
     race_reset(&r,&trk,0,3,RIVALS,5u);r.started=true;r.s=200.f;r.z=0;r.speed=0;
     for(int i=0;i<RIVALS;i++){r.rv[i].s=-500.f;r.rv[i].speed=0;}
     r.item=ITM_MINE;race_tick(&r,&trk,(controls){.use=true});r.speed=0;
     r.rv[0].s=180.f;r.rv[0].z=0;r.rv[0].aim=0;r.rv[0].speed=20.f;r.rv[0].think_t=99.f;
     for(int i=0;i<240&&r.rv[0].spin_t<=0;i++){r.rv[0].think_t=99.f;r.rv[0].aim=0;race_tick(&r,&trk,(controls){0});}
     CHECK(r.rv[0].spin_t>0,32,"the mine did not stop the ship behind");
     race_reset(&r,&trk,0,3,RIVALS,5u);r.bubble_t=5.f;hit_racer(&r,-1);
     CHECK(r.bubble_t==0&&r.spin_t==0&&r.shield==ship_kinds[0].shield,33,"the shield did not take the hit");}
    /* a hit costs shield, a hoop pays */
    {race r;race_reset(&r,&trk,0,3,0,1u);
     int ri=-1;for(int i=0;i<trk.nit;i++)if(trk.it[i].kind==IT_ROCK){ri=i;break;}
     r.s=trk.it[ri].s-.01f;r.z=trk.it[ri].lat;r.next=ri;r.speed=20.f;race_tick(&r,&trk,(controls){0});
     CHECK(r.shield<100.f,8,"rock did no harm");
     race_reset(&r,&trk,0,3,0,1u);
     int gi=-1;for(int i=0;i<trk.nit;i++)if(trk.it[i].kind==IT_RING){gi=i;break;}
     r.s=trk.it[gi].s-.01f;r.z=trk.it[gi].lat;r.next=gi;r.speed=20.f;race_tick(&r,&trk,(controls){0});
     CHECK(r.rings==1&&r.score==100&&r.got[gi],9,"ring not taken");}
    /* the save survives a round trip, and a file from nowhere is refused */
    {save_data s,t2;save_defaults(&s);s.ship=2;s.track=3;s.laps_i=1;s.music=0;s.mode=MODE_CHAMP;s.champ_best=31;s.champ_wins=2;
     s.best_time[3][1]=83.25f;s.best_lap[3][1]=20.5f;s.best_score[3][1]=4321;s.best_place[3][1]=2;
     char p[512];snprintf(p,sizeof p,"%s/scarab_save.txt",dir?dir:".");
     CHECK(save_write(&s,p),10,"save write");CHECK(save_read(&t2,p),11,"save read");
     CHECK(t2.ship==2&&t2.track==3&&t2.laps_i==1&&t2.music==0&&t2.mode==MODE_CHAMP&&t2.champ_best==31&&t2.champ_wins==2
           &&fabsf(t2.best_time[3][1]-83.25f)<1e-3f&&t2.best_score[3][1]==4321&&t2.best_place[3][1]==2,12,"save content");
     FILE *f=fopen(p,"w");fputs("ship 9\ntrack -4\n",f);fclose(f);
     CHECK(!save_read(&t2,p)&&t2.ship==0&&t2.track==0,13,"bad save accepted");remove(p);}
    /* the synthesiser makes sound, bounded, with music and effects */
    {synth_init(&g_syn);static int16_t buf[SR*2];g_syn.theme=TH_TUNNEL;snd_engine(300,.6f,.4f,.2f);snd_ring(3);snd_boom();snd_fanfare();snd_pod();
     synth_render(&g_syn,buf,SR*2);int peak=0;long nz=0;
     for(int i=0;i<SR*2;i++){int v=abs(buf[i]);if(v>peak)peak=v;nz+=v>200;}
     CHECK(peak>3000&&peak<=22000&&nz>SR/2,14,"sound peak %d active %ld",peak,nz);}
    /* real frames */
    e3d_t *e=e3d_create(W,H,1);uint16_t *px=malloc((W+8)*H*2);CHECK(e&&px,15,"renderer");
    g_sky_cache=malloc(W*H*2);
    static world w;memset(&w,0,sizeof w);w.e=e;w.a=&a;w.t=&trk;w.land=&land;w.bd=&bd;w.ctx=&ctx;
    e3d_set_background_rows(e,background,&ctx);e3d_set_focal(e,F);
    static game g;memset(&g,0,sizeof g);save_defaults(&g.save);g.track_loaded=-1;
    static const char *names[TRACKS]={"race_canyon","race_foret","race_ocean","race_tunnel"};
    actions none={0};
    for(int t=0;t<TRACKS;t++){
        g.save.track=t;g.save.ship=t%SHIPS;g.save.mode=MODE_RACE;game_start_race(&g,&w);
        g.state=ST_RACE;g.r.started=true;
        for(int i=0;i<60*(6+t);i++){race_tick(&g.r,&trk,autopilot(&g.r,&trk));g.r.events=0;}
        for(int pass=0;pass<2;pass++){       /* twice: the second frame reads the sky from the cache */
            for(int i=0;i<(W+8)*H;i++)px[i]=0x1234;
            game_frame(&g,&w,&none,1.f/120.f,px,W+8,(unsigned)(96+t*6));
        }
        CHECK(e3d_get_stats(e)->tris_drawn>0,16,"nothing drawn");
        for(int y=0;y<H;y++)for(int x=W;x<W+8;x++)CHECK(px[y*(W+8)+x]==0x1234,17,"stride written");
        printf("  frame %-12s objects %3d  tris %4d  halos %2d  pools %2d  place %d\n",names[t],e3d_get_stats(e)->objects,e3d_get_stats(e)->tris_drawn,w.nhalo,ctx.npool,g.r.place);
        CHECK(snapshot(dir,names[t],px,W+8),18,"snapshot");
    }
    g.save.track=0;g.save.ship=0;g.save.mode=MODE_RACE;game_title(&g,&w);game_frame(&g,&w,&none,1.f/60.f,px,W+8,7);CHECK(snapshot(dir,"title",px,W+8),18,"snapshot");
    game_start_race(&g,&w);game_frame(&g,&w,&none,.5f,px,W+8,8);CHECK(snapshot(dir,"countdown",px,W+8),18,"snapshot");
    g.state=ST_RACE;g.r.started=true;for(int i=0;i<60*4;i++){race_tick(&g.r,&trk,autopilot(&g.r,&trk));g.r.events=0;}
    g.state=ST_PAUSE;game_frame(&g,&w,&none,1.f/60.f,px,W+8,9);CHECK(snapshot(dir,"pause",px,W+8),18,"snapshot");
    {actions tap={0};tap.tap=true;tap.tx=W/2;tap.ty=72+4*19+2;g_quit=0;game_frame(&g,&w,&tap,1.f/60.f,px,W+8,9);
     CHECK(g_quit==1,19,"pause menu cannot quit");g_quit=0;}
    g.state=ST_RACE;drive(&g.r,&trk,120*500);
    g.save_path=NULL;game_finish(&g,&w);game_frame(&g,&w,&none,1.f/60.f,px,W+8,10);CHECK(snapshot(dir,"result",px,W+8),18,"snapshot");
    /* a whole championship through the menus */
    {g.save.mode=MODE_CHAMP;game_title(&g,&w);actions ok={0};ok.ok=true;g.m.sel=0;game_frame(&g,&w,&ok,1.f/60.f,px,W+8,11);
     CHECK(g.in_champ&&g.state==ST_COUNT&&g.champ_round==0,40,"championship did not start");
     for(int round=0;round<TRACKS;round++){
         CHECK(g.champ_round==round&&w.t->theme==track_defs[round].theme,41,"round %d on the wrong circuit",round);
         g.state=ST_RACE;drive(&g.r,&trk,120*500);game_finish(&g,&w);
         g.m.sel=0;game_frame(&g,&w,&ok,1.f/60.f,px,W+8,12);
     }
     int sum=0;for(int i=0;i<RACERS;i++)sum+=g.champ_pts[i];
     CHECK(g.state==ST_CHAMP&&sum==TRACKS*31,42,"championship ended in state %d with %d points",g.state,sum);
     game_frame(&g,&w,&none,1.f/60.f,px,W+8,13);CHECK(snapshot(dir,"championship",px,W+8),18,"snapshot");
     printf("  championship: you %d points, rivals %d %d %d %d %d\n",g.champ_pts[0],g.champ_pts[1],g.champ_pts[2],g.champ_pts[3],g.champ_pts[4],g.champ_pts[5]);}
    {actions tap={0};tap.tap=true;tap.tx=40;tap.ty=40+7*19+2;g.save.mode=MODE_RACE;game_title(&g,&w);g_quit=0;game_frame(&g,&w,&tap,1.f/60.f,px,W+8,9);
     CHECK(g_quit==1,20,"title menu cannot quit");}
    printf("SCARAB X-9 v0.4: %d circuits, %d ships, %d rivals, items, championship, light, save, sound, menus and frames OK\n",TRACKS,SHIPS,RIVALS);
    assets_close(&a);e3d_destroy(e);free(px);free(g_sky_cache);return 0;
}
#else
/* ── On the panel ──────────────────────────────────────────────────────── */
#define DATA_DIR "/sd/data/scarab_x9"
#define SAVE_PATH DATA_DIR "/save.txt"
#if SCARAB_BENCH
#define APP_ID "youkorr.scarab_x9_bench"
#define APP_NAME "SCARAB X-9 BENCH"
#else
#define APP_ID "youkorr.scarab_x9"
#define APP_NAME "SCARAB X-9"
#endif
PAPP_MANIFEST(.id=APP_ID,.name=APP_NAME,.version=PAPP_APP_VERSION,.main_stack=16384);
typedef struct {unsigned n;int track;uint64_t time,geo,raster,submit,tris,objs;unsigned sram,dma,psram;} sample;
static void sample_close(sample *row){
    row->sram=papp_mem_free_size(PAPP_MEM_FAST);row->dma=papp_mem_free_size(PAPP_MEM_FAST|PAPP_MEM_DMA);row->psram=papp_mem_free_size(PAPP_MEM_LARGE);
}
static void write_csv(const char *path,const sample *logs,unsigned used){
    FILE *f=fopen(path,"w");if(!f)return;
    fprintf(f,"track,frames,mean_frame_us,mean_geom_us,mean_raster_us,mean_submit_us,mean_tris,mean_objects,sram_free,dma_free,psram_free\n");
    for(unsigned i=used>256?used-256:0;i<used;i++){
        const sample *r=&logs[i%256];double n=r->n?r->n:1;
        fprintf(f,"%s,%u,%.2f,%.2f,%.2f,%.2f,%.1f,%.1f,%u,%u,%u\n",track_names[r->track],r->n,r->time/n,r->geo/n,r->raster/n,r->submit/n,r->tris/n,r->objs/n,r->sram,r->dma,r->psram);
    }
    fclose(f);
}
int main(int argc,char **argv){
    (void)argc;(void)argv;
    p4g_papp d={0};static assets a;static track trk;static landscape land;static bend bd;static background_ctx ctx;
    e3d_t *e=NULL;sample *logs=NULL;unsigned used=0,frames=0;int rc=1;bool audio=false;
    static game g;memset(&g,0,sizeof g);
    if(!p4g_papp_open(&d,W,H,PAPP_SCALE_FIT_ASPECT))goto done;
    e=e3d_create(W,H,2);
    if(!e||!assets_open(&a))goto done;
    e3d_set_focal(e,F);e3d_set_background_rows(e,background,&ctx);
    logs=papp_alloc(256*sizeof(*logs),PAPP_MEM_LARGE,64);if(!logs)goto done;
    g_sky_cache=papp_alloc(W*H*2,PAPP_MEM_LARGE,64);       /* without it the sky is painted every frame */
    static world w;memset(&w,0,sizeof w);w.e=e;w.a=&a;w.t=&trk;w.land=&land;w.bd=&bd;w.ctx=&ctx;
    mkdir("/sd/data",0777);mkdir(DATA_DIR,0777);
    save_read(&g.save,SAVE_PATH);g.save_path=SCARAB_BENCH?NULL:SAVE_PATH;g.track_loaded=-1;
    audio=audio_start();
    papp_input_flush();
    input_state in={0};
    sample row={0};
#if SCARAB_BENCH
    /* 150 frames on each circuit against the rivals, two race ticks a frame, the autopilot driving */
    int bench_track=0,bench_frames=0;
    g.save.track=0;g.save.ship=0;g.save.laps_i=0;g.save.mode=MODE_RACE;game_start_race(&g,&w);g.state=ST_RACE;g.r.started=true;
#else
    game_title(&g,&w);
#endif
    int64_t previous=papp_time_us();rc=0;unsigned frame=0;
    while(!papp_exit_requested()&&!g_quit){
        int64_t start=papp_time_us();
        float dt=clampf((float)(start-previous)*1e-6f,0.f,.1f);previous=start;
        actions act=read_input(d.surface,&in);
#if SCARAB_BENCH
        memset(&act,0,sizeof act);dt=2.f*STEP;
        controls c=autopilot(&g.r,&trk);act.steer=c.steer;act.boost=c.boost;act.use=c.use;
        if(g.r.done){race_reset(&g.r,&trk,g.save.ship,3,RIVALS,frame);g.r.started=true;g.state=ST_RACE;}
#endif
        if(!p4g_begin(&d.target)){rc=2;break;}
        game_frame(&g,&w,&act,dt,d.target.pixels,d.target.stride,frame++);
#if SCARAB_BENCH
        char b[32];snprintf(b,sizeof b,"BENCH %d/4 %s",bench_track+1,track_names[bench_track]);
        text_c(d.target.pixels,d.target.stride,W/2,H-40,b,0x07ff,1);
#endif
        int64_t p0=papp_time_us();int pr=p4g_end(&d.target);int64_t p1=papp_time_us();
        if(pr){rc=3;break;}
        const e3d_stats *st=e3d_get_stats(e);frames++;
        row.n++;row.track=game_track(&g);row.time+=p1-start;row.geo+=st->t_geom_us;row.raster+=st->t_raster_us;row.submit+=p1-p0;row.tris+=st->tris_drawn;row.objs+=st->objects;
        if(row.n==50){sample_close(&row);logs[used++%256]=row;row=(sample){0};}
#if SCARAB_BENCH
        if(++bench_frames==150){
            bench_frames=0;
            if(++bench_track==TRACKS)break;
            g.save.track=bench_track;g.save.ship=bench_track%SHIPS;game_start_race(&g,&w);g.state=ST_RACE;g.r.started=true;
        }
#endif
    }
    if(row.n){sample_close(&row);logs[used++%256]=row;}
    write_csv(SCARAB_BENCH?"/sd/scarab_x9_bench.csv":"/sd/scarab_x9.csv",logs,used);
    {
        FILE *f=fopen(SCARAB_BENCH?"/sd/scarab_x9_bench_status.txt":"/sd/scarab_x9_status.txt","w");
        if(f){
            fprintf(f,"version=0.4\nframes=%u\ntrack=%d\nlap=%d\nplace=%d\nrings=%d\nscore=%d\naudio_started=%d\nsky_cache=%d\nchip_rev=%d\ncomplete=%d\n",
                frames,game_track(&g),g.r.lap,g.r.place,g.r.rings,g.r.score,audio,g_sky_cache!=NULL,papp_chip_rev(),rc==0&&(!SCARAB_BENCH||frames==600));
            fclose(f);
        }
    }
    if(!SCARAB_BENCH)save_write(&g.save,SAVE_PATH);
done:
    if(audio)audio_stop();
    if(logs)papp_free(logs);
    if(g_sky_cache){papp_free(g_sky_cache);g_sky_cache=NULL;}
    if(e)e3d_destroy(e);
    assets_close(&a);p4g_papp_close(&d);
    return rc;
}
#endif
