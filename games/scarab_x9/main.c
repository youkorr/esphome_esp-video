/* SCARAB X-9 - an original antigravity racer for the ESP32-P4 Launcher, on
 * the SDK 0.9 E3D renderer. No proprietary assets: every mesh, picture and
 * sound is made by this code.
 *
 * v0.3: menus you can leave by touch, a pause, saved settings and records,
 * four closed circuits in four settings (canyon, forest, ocean, neon
 * tunnel) raced over 3 or 4 laps, hoops worth points in rows, boost pads,
 * obstacles, three ships, and a synthesised engine, effects and music. */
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
static const int lap_counts[LAP_CHOICES]={3,4};
typedef struct {
    int ship,track,laps_i,music,sound;
    float best_time[TRACKS][LAP_CHOICES],best_lap[TRACKS][LAP_CHOICES];
    int best_score[TRACKS][LAP_CHOICES];
} save_data;
static void save_defaults(save_data *s){memset(s,0,sizeof *s);s->music=1;s->sound=1;}
static bool save_write(const save_data *s,const char *path){
    FILE *f=fopen(path,"w");if(!f)return false;
    fprintf(f,"scarab_x9 1\nship %d\ntrack %d\nlaps %d\nmusic %d\nsound %d\n",s->ship,s->track,s->laps_i,s->music,s->sound);
    for(int t=0;t<TRACKS;t++)for(int l=0;l<LAP_CHOICES;l++)
        fprintf(f,"rec %d %d %.3f %.3f %d\n",t,l,(double)s->best_time[t][l],(double)s->best_lap[t][l],s->best_score[t][l]);
    return fclose(f)==0;
}
static bool save_read(save_data *s,const char *path){
    save_defaults(s);
    FILE *f=fopen(path,"r");if(!f)return false;
    char line[96];bool ok=false;
    while(fgets(line,sizeof line,f)){
        int a,b,c;double x,y;
        if(!strncmp(line,"scarab_x9 1",11))ok=true;
        else if(sscanf(line,"ship %d",&a)==1&&a>=0&&a<SHIPS)s->ship=a;
        else if(sscanf(line,"track %d",&a)==1&&a>=0&&a<TRACKS)s->track=a;
        else if(sscanf(line,"laps %d",&a)==1&&a>=0&&a<LAP_CHOICES)s->laps_i=a;
        else if(sscanf(line,"music %d",&a)==1)s->music=a!=0;
        else if(sscanf(line,"sound %d",&a)==1)s->sound=a!=0;
        else if(sscanf(line,"rec %d %d %lf %lf %d",&a,&b,&x,&y,&c)==5&&a>=0&&a<TRACKS&&b>=0&&b<LAP_CHOICES){
            s->best_time[a][b]=(float)x;s->best_lap[a][b]=(float)y;s->best_score[a][b]=c;
        }
    }
    fclose(f);return ok;
}

/* ── The world ─────────────────────────────────────────────────────────── */
typedef struct {
    e3d_mesh *ship[SHIPS],*cube,*core,*ring,*pine,*rock,*buoy,*arch,*arch_glow,*pad,*disc;
} assets;
static bool assets_open(assets *a){
    for(int i=0;i<SHIPS;i++)if(!(a->ship[i]=ship_mesh(i)))return false;
    a->cube=cube_mesh();a->core=e3d_mesh_sphere(1.f,8,4,255,140,45);a->ring=ring_mesh();a->pine=pine_mesh();
    a->rock=rock_mesh();a->buoy=buoy_mesh();a->arch=arch_mesh();a->arch_glow=arch_glow_mesh();a->pad=pad_mesh();a->disc=disc_mesh();
    return a->cube&&a->core&&a->ring&&a->pine&&a->rock&&a->buoy&&a->arch&&a->arch_glow&&a->pad&&a->disc;
}
static void assets_close(assets *a){
    e3d_mesh **all=(e3d_mesh **)a;
    for(size_t i=0;i<sizeof *a/sizeof(e3d_mesh *);i++)if(all[i])e3d_mesh_free(all[i]);
    memset(a,0,sizeof *a);
}
typedef struct {
    e3d_t *e;assets *a;track *t;landscape *land;bend *bd;background_ctx *ctx;int theme_ready;
} world;
static void world_theme(world *w){
    if(w->theme_ready==w->t->theme+1)return;
    landscape_init(w->land,w->t->theme);w->theme_ready=w->t->theme+1;
    const theme_def *T=&themes[w->t->theme];
    e3d_params *p=e3d_params_get(w->e);
    p->ambient=T->ambient;p->diffuse=.80f;p->specular=.52f;p->shininess=24.f;
    p->dither=true;p->aa=2;p->shadows=false;p->fog_density=T->fog;p->fog_keep_bg=true;p->fog_rgb565=c565(T->haze);
    e3d_light *l=e3d_light_get(w->e);l->pos[0]=4;l->pos[1]=6;l->pos[2]=-3;l->r=(float)T->light.r;l->g=(float)T->light.g;l->b=(float)T->light.b;
}
static uint32_t ring_colour(int theme,int row,bool next,unsigned frame){
    static const uint32_t base[THEMES]={0xffc23a,0xfff27a,0xff7ad0,0x46f0ff};
    uint32_t c=base[theme];
    if(next&&((frame/6u)&1u))c=0xffffff;
    (void)row;return c;
}
/* Everything on the road and beside it, then the ship. */
static void render_world(world *w,const race *r,unsigned frame){
    e3d_t *e=w->e;assets *a=w->a;const track *t=w->t;const int th=t->theme;
    float scam=r->s-SHIP_X,camz=r->z*.5f;
    bend_build(w->bd,t,scam);
    w->ctx->bg=w->land;w->ctx->bd=w->bd;w->ctx->scam=scam;w->ctx->camz=camz;w->ctx->frame=frame;
    e3d_camera *cam=e3d_cam(e);cam->pos[0]=0;cam->pos[1]=CAM_Y;cam->pos[2]=camz;cam->pitch=CAM_PITCH;cam->heading=0;cam->tilt=0;
    float wx,wz,yaw;
    /* scenery props on a grid fixed to the track, so they do not swim */
    const float P=th==TH_TUNNEL?9.f:th==TH_FOREST?8.f:th==TH_OCEAN?12.f:10.f;
    for(float g=ceilf(scam/P)*P;g<scam+DRAW_FAR;g+=P){
        float d=g-scam;if(d<.5f)continue;
        int gi=(int)lrintf(g/P);uint32_t hsh=hash32((uint32_t)gi*2654435761u);
        if(th==TH_TUNNEL){
            bend_place(w->bd,d,0,&wx,&wz,&yaw);
            object(e,a->arch,wx,GROUND_Y,wz,1,1,1,yaw,0,E3D_FLAT,-1);
            object(e,a->arch_glow,wx,GROUND_Y,wz,1,1,1,yaw,0,E3D_UNLIT|E3D_FLAT,(gi&1)?0xff40d0:0x40e8ff);
            continue;
        }
        for(int s=-1;s<=1;s+=2){
            if(th==TH_DESERT){
                bend_place(w->bd,d,s*(TRACK_HALF+.9f),&wx,&wz,&yaw);
                object(e,a->cube,wx,GROUND_Y+1.05f,wz,.11f,1.05f,.11f,yaw,0,E3D_FLAT,0x2b3036);
                object(e,a->cube,wx,GROUND_Y+2.18f,wz,.17f,.09f,.17f,yaw,0,E3D_UNLIT,(gi&3)?0xffa14a:0x63e3ff);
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
                if(d<60.f&&((hsh>>(s>0?20:24))&1u)){
                    bend_place(w->bd,d+P*.5f,s*(TRACK_HALF+11.f+(float)((hsh>>9)&3u)*2.f),&wx,&wz,&yaw);
                    object(e,a->pine,wx,GROUND_Y,wz,1.1f,1.1f,1.1f,0,0,0,-1);
                }
            }else{
                bend_place(w->bd,d,s*(TRACK_HALF+.5f),&wx,&wz,&yaw);
                object(e,a->cube,wx,GROUND_Y+1.6f,wz,.08f,1.6f,.08f,yaw,0,E3D_FLAT,0x9aa0a8);
                object(e,a->cube,wx,GROUND_Y+3.2f,wz+(float)(-s)*.35f,.10f,.06f,.45f,yaw,0,E3D_FLAT,0x9aa0a8);
                object(e,a->cube,wx,GROUND_Y+3.12f,wz+(float)(-s)*.6f,.12f,.05f,.18f,yaw,0,E3D_UNLIT,0xfff2c0);
                if(((hsh>>(s>0?5:9))&3u)==0&&d>10.f){
                    bend_place(w->bd,d,s*(12.f+(float)((hsh>>13)&7u)),&wx,&wz,&yaw);
                    float bob=.12f*sinf(frame*.05f+gi);
                    object(e,a->buoy,wx,GROUND_Y-.2f+bob,wz,1,1,1,0,bob*20.f,0,-1);
                }
            }
        }
    }
    /* the start line: two posts and a banner */
    for(int lap=r->lap;lap<=r->lap+1;lap++){
        float d=lap*t->L-scam;
        if(d<.5f||d>DRAW_FAR)continue;
        for(int s=-1;s<=1;s+=2){
            bend_place(w->bd,d,s*(TRACK_HALF+.4f),&wx,&wz,&yaw);
            object(e,a->cube,wx,GROUND_Y+2.3f,wz,.25f,2.3f,.25f,yaw,0,E3D_FLAT,0xe8e8e8);
        }
        bend_place(w->bd,d,0,&wx,&wz,&yaw);
        object(e,a->cube,wx,GROUND_Y+4.5f,wz,.2f,.45f,TRACK_HALF+.6f,yaw,0,E3D_UNLIT,(frame/15u)&1u?0xffffff:0x202020);
    }
    /* hoops, pads and obstacles, this lap's and the start of the next */
    for(int pass=0;pass<2;pass++){
        float base=(r->lap+pass)*t->L;
        for(int i=pass?0:r->next>0?r->next-1:0;i<t->nit;i++){
            const item *it=&t->it[i];float d=base+it->s-scam;
            if(d>DRAW_FAR)break;
            if(d<.3f)continue;
            if(!pass&&i<MAX_ITEMS&&r->got[i])continue;
            bend_place(w->bd,d,it->lat,&wx,&wz,&yaw);
            if(it->kind==IT_RING){
                bool next=!pass&&i==r->next;
                object(e,a->ring,wx,HOVER_Y+.1f,wz,1,1,1,yaw,(float)(frame*2u%360u),E3D_UNLIT|E3D_FLAT,(int32_t)ring_colour(th,it->row,next,frame));
            }else if(it->kind==IT_PAD){
                object(e,a->pad,wx,GROUND_Y+.03f,wz,1.4f,1,1.3f,yaw,0,E3D_UNLIT|E3D_FLOOR,((frame/8u)&1u)?0x5ff4ff:0x2aa8ff);
            }else{
                if(th==TH_OCEAN)object(e,a->buoy,wx,GROUND_Y,wz,1.2f,1.2f,1.2f,yaw,0,0,-1);
                else if(th==TH_TUNNEL){
                    object(e,a->cube,wx,GROUND_Y+.7f,wz,.3f,.7f,1.0f,yaw,0,E3D_FLAT,0x30101c);
                    object(e,a->cube,wx-.2f,GROUND_Y+1.3f,wz,.32f,.08f,1.02f,yaw,0,E3D_UNLIT,(frame/10u)&1u?0xff2050:0x801030);
                }else object(e,a->rock,wx,GROUND_Y+.45f,wz,1.2f,.95f,1.1f,yaw+(float)(i*37),0,E3D_FLAT,th==TH_FOREST?0x7a7a70:-1);
            }
        }
    }
    /* the ship, its shadow and its engines */
    const ship_kind *k=&ship_kinds[r->ship];
    bend_place(w->bd,SHIP_X,r->z,&wx,&wz,&yaw);
    float sy=HOVER_Y+.035f*sinf(frame*.16f);
    float syaw=yaw+clampf(r->vz*1.6f,-12.f,12.f);
    object(e,a->disc,wx+.1f,GROUND_Y+.02f,wz,1.7f*SHIP_S/.62f,1,1.25f*SHIP_S/.62f,syaw,0,E3D_UNLIT|E3D_FLOOR,th==TH_TUNNEL?0x050308:0x1d1618);
    object(e,a->ship[r->ship],wx,sy,wz,SHIP_S,SHIP_S,SHIP_S,syaw,r->roll,0,-1);
    e3d_mat m;model(&m,wx,sy,wz,SHIP_S,SHIP_S,SHIP_S,syaw,r->roll);
    for(int j=0;j<k->neng;j++){
        float p[3]={k->eng[j].x,k->eng[j].y,k->eng[j].z};e3d_apply(&m,p);
        float pulse=(.62f+.07f*sinf(frame*.44f+j))*k->eng[j].r*SHIP_S/.62f;
        if(r->boosting||r->boost_t>0)pulse*=1.35f;
        float len=.25f*SHIP_S/.62f*(1.f+r->speed*.02f);
        object(e,a->core,p[0],p[1],p[2],len,pulse,pulse,syaw,r->roll,E3D_UNLIT,(int32_t)k->glow);
        object(e,a->core,p[0]-.05f,p[1],p[2],len*.55f,pulse*.5f,pulse*.5f,syaw,r->roll,E3D_UNLIT,(int32_t)k->glow_core);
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
static void minimap(uint16_t *px,int stride,const track *t,const race *r,int x0,int y0,int mw,int mh,unsigned frame){
    float sx=(t->maxx-t->minx),sy=(t->maxy-t->miny);float sc=fminf((mw-4)/fmaxf(sx,1.f),(mh-4)/fmaxf(sy,1.f));
    dim(px,stride,x0,y0,mw,mh);
    for(int i=0;i<t->n;i+=3){
        int x=x0+2+(int)((t->mx[i]-t->minx)*sc),y=y0+2+(int)((t->my[i]-t->miny)*sc);
        if(x>=0&&x<W&&y>=0&&y<H)px[y*stride+x]=0xbdf7;
    }
    int i0=0;{int x=x0+2+(int)((t->mx[i0]-t->minx)*sc),y=y0+2+(int)((t->my[i0]-t->miny)*sc);rect(px,stride,x-1,y-1,3,3,0xffff);}
    float s=fmodf(r->s,t->L);if(s<0)s+=t->L;int i=(int)s%t->n;
    int x=x0+2+(int)((t->mx[i]-t->minx)*sc),y=y0+2+(int)((t->my[i]-t->miny)*sc);
    rect(px,stride,x-2,y-2,5,5,(frame/8u)&1u?0xf4a6:0xffe0);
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
typedef struct {bool up,down,left,right,ok,back,pause,tap;int tx,ty;float steer;bool boost,touching;} actions;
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

/* ── Input ─────────────────────────────────────────────────────────────── */
#ifndef SCARAB_HOST
typedef struct {uint32_t prev;int ntouch;bool keys[8];} input_state;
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
    if(papp_input_key_down(0x50))a.steer=-1.f;
    if(papp_input_key_down(0x4f))a.steer=1.f;
    if(papp_input_key_down(0x2c))a.boost=true;
    a.up|=key_edge(s,0,0x52);a.down|=key_edge(s,1,0x51);a.left|=key_edge(s,2,0x50);a.right|=key_edge(s,3,0x4f);
    a.ok|=key_edge(s,4,0x28);a.back|=key_edge(s,5,0x29);a.pause|=key_edge(s,6,0x29)|key_edge(s,7,0x13);
    papp_touch_point_t tp[3];int n=papp_disp_touch(surf,tp,3);
    if(n>0&&s->ntouch==0){a.tap=true;a.tx=tp[0].x;a.ty=tp[0].y;}
    for(int i=0;i<n&&i<3;i++){
        a.touching=true;
        int x=tp[i].x;
        if(x<W*.38f)a.steer=-clampf((W*.38f-x)/(W*.25f)+.35f,0,1);
        else if(x>W*.62f)a.steer=clampf((x-W*.62f)/(W*.25f)+.35f,0,1);
        else a.boost=true;
    }
    s->ntouch=n>0?n:0;
    return a;
}
#endif

/* ── The game ──────────────────────────────────────────────────────────── */
enum {ST_TITLE,ST_COUNT,ST_RACE,ST_PAUSE,ST_RESULT};
static const char *const ship_names[SHIPS]={"SCARAB X-9","LANCE R-3","BASTION K-7"};
static const char *const track_names[TRACKS]={"CANYON","FORET","OCEAN","TUNNEL NEON"};
static const char *const lap_names[LAP_CHOICES]={"3","4"};
static const char *const onoff[2]={"NON","OUI"};
typedef struct {
    int state;float count_t,msg_t;char msg[32];
    race r;bool new_record;int result_sel;
    save_data save;const char *save_path;
    menu m;int track_loaded,last_count;float idle_s;
} game;
static void game_start_race(game *g,world *w){
    track_build(w->t,g->save.track);g->track_loaded=g->save.track;world_theme(w);
    race_reset(&g->r,w->t,g->save.ship,lap_counts[g->save.laps_i]);
    g->state=ST_COUNT;g->count_t=3.6f;g->last_count=4;g->msg_t=0;g->new_record=false;
    snd_theme(w->t->theme);
}
static void game_title(game *g,world *w){
    if(g->track_loaded!=g->save.track){track_build(w->t,g->save.track);g->track_loaded=g->save.track;}
    world_theme(w);
    race_reset(&g->r,w->t,g->save.ship,99);g->r.speed=20.f;g->r.s=10.f;
    g->state=ST_TITLE;g->m.sel=0;snd_theme(w->t->theme);
}
static void game_finish(game *g){
    int t=g->save.track,l=g->save.laps_i;race *r=&g->r;
    g->new_record=false;
    if(!r->dead){
        if(g->save.best_time[t][l]<=0||r->time<g->save.best_time[t][l]){g->save.best_time[t][l]=r->time;g->new_record=true;}
        if(g->save.best_lap[t][l]<=0||(r->best_lap>0&&r->best_lap<g->save.best_lap[t][l]))g->save.best_lap[t][l]=r->best_lap;
        if(r->score>g->save.best_score[t][l]){g->save.best_score[t][l]=r->score;g->new_record=true;}
    }
    if(g->save_path)save_write(&g->save,g->save_path);
    g->state=ST_RESULT;g->m.sel=0;
    if(r->dead)snd_fail();else if(g->new_record)snd_fanfare();else snd_lap();
}
static void say(game *g,const char *s,float t){snprintf(g->msg,sizeof g->msg,"%s",s);g->msg_t=t;}
/* Sounds and messages for what the race reported since the last frame. */
static void game_events(game *g){
    race *r=&g->r;unsigned ev=r->events;r->events=0;
    if(ev&EV_RING)snd_ring(r->chain);
    if(ev&EV_PAD){snd_pad();say(g,"TURBO",.8f);}
    if(ev&EV_ROCK)snd_crash();
    if(ev&EV_WALL)snd_wall();
    if((ev&EV_LAP)&&!(ev&EV_FINISH)){
        snd_lap();
        if(ev&EV_BEST)say(g,"MEILLEUR TOUR",1.6f);
        else if(r->lap==r->laps-1)say(g,"DERNIER TOUR",1.6f);
        else{char b[24];snprintf(b,sizeof b,"TOUR %d",r->lap+1);say(g,b,1.4f);}
    }
}
static void hud(uint16_t *px,int stride,const game *g,const track *t,unsigned frame){
    const race *r=&g->r;const ship_kind *k=&ship_kinds[r->ship];char b[40];
    rect(px,stride,0,0,W,20,0x18e3);
    snprintf(b,sizeof b,"TOUR %d/%d",r->lap+1>r->laps?r->laps:r->lap+1,r->laps);text(px,stride,6,6,b,0xffff,1);
    fmt_time(b,sizeof b,r->time>0?r->time:1e-4f);text_c(px,stride,W/2,3,b,0xffff,2);
    char bl[16];fmt_time(bl,sizeof bl,r->best_lap);snprintf(b,sizeof b,"MEILLEUR %s",bl);text(px,stride,6,24,b,0xbdf7,1);
    /* the pause button */
    rect(px,stride,W-26,2,22,16,0x4208);rect(px,stride,W-20,5,3,10,0xffff);rect(px,stride,W-13,5,3,10,0xffff);
    minimap(px,stride,t,r,W-66,24,60,46,frame);
    rect(px,stride,0,H-26,W,26,0x18e3);
    text(px,stride,6,H-23,"BOUCLIER",0xffff,1);bar(px,stride,6,H-12,W/5,7,r->shield/k->shield,r->shield<k->shield*.3f&&((frame/6u)&1u)?0xf800:0xcde3);
    text(px,stride,W-W/5-6,H-23,"TURBO",0xffff,1);bar(px,stride,W-W/5-6,H-12,W/5,7,r->energy/k->boost,0xfac0);
    snprintf(b,sizeof b,"%03d KM/H",(int)(r->speed*13.f));text_c(px,stride,W/2,H-23,b,0xffff,1);
    snprintf(b,sizeof b,"SCORE %05d  %d/%d",r->score,r->rings,r->ring_total);text_c(px,stride,W/2,H-12,b,0xbdf7,1);
    if(r->popup_t>0){
        snprintf(b,sizeof b,r->popup_mul>1?"+%d  X%d":"+%d",r->popup_pts,r->popup_mul);
        text_c(px,stride,W/2,42-(int)((1.f-r->popup_t)*10.f),b,0xffe0,2);
    }
    if(g->msg_t>0)text_c(px,stride,W/2,64,g->msg,0xf4a6,2);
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

/* ── One frame of the game ─────────────────────────────────────────────── */
static int g_quit;   /* set when the player chooses to leave */
static void game_frame(game *g,world *w,const actions *a,float dt,uint16_t *px,int stride,unsigned frame){
    race *r=&g->r;const track *t=w->t;
    g->msg_t=fmaxf(0.f,g->msg_t-dt);
    int ticks=(int)lrintf(dt/STEP);if(ticks<1)ticks=1;if(ticks>12)ticks=12;
    if(g->state==ST_TITLE){
        for(int i=0;i<ticks;i++){race_tick(r,t,autopilot(r,t));}
        r->events=0;r->shield=ship_kinds[r->ship].shield;r->done=false;
    }else if(g->state==ST_COUNT){
        g->count_t-=dt;int c=(int)ceilf(g->count_t-.6f);
        if(c!=g->last_count&&c>=0){g->last_count=c;snd_beep(c==0);}
        if(g->count_t<=.6f&&!r->started){r->started=true;g->state=ST_RACE;say(g,"GO",.8f);}
    }else if(g->state==ST_RACE){
        controls c={a->steer,a->boost};
        for(int i=0;i<ticks;i++)race_tick(r,t,c);
        game_events(g);
        if(r->done)game_finish(g);
        if(a->pause||(a->tap&&a->tx>W-34&&a->ty<24)){g->state=ST_PAUSE;g->m.sel=0;snd_choose();}
    }else if(g->state==ST_RESULT){
        for(int i=0;i<ticks;i++){if(r->speed>0)r->speed=fmaxf(0.f,r->speed-.15f);r->s+=r->speed*STEP;}
    }
    /* sound follows the state */
    const ship_kind *k=&ship_kinds[r->ship];
    bool live=g->state==ST_RACE||g->state==ST_COUNT||g->state==ST_TITLE;
    float sp=r->speed/k->top;
    snd_engine(live?110.f+sp*240.f+(r->boosting?60.f:0.f):60.f,live?(g->state==ST_TITLE?.25f:.55f):0.f,
               (r->boosting||r->boost_t>0)&&live?.55f:.08f*sp,live?r->offroad*.7f:0.f);
    g_syn.music_on=g->save.music;g_syn.sound_on=g->save.sound;
    /* the picture */
    e3d_begin(w->e,px,stride);
    render_world(w,r,frame);
    e3d_end(w->e);
    char b[48];
    if(g->state==ST_TITLE){
        rect(px,stride,0,0,W,30,0x18e3);
        text_c(px,stride,W/2,6,"SCARAB X-9",0xf4a6,3);
        static mrow rows[7];
        rows[0]=(mrow){"JOUER",0,0,0};
        rows[1]=(mrow){"VAISSEAU",&g->save.ship,SHIPS,ship_names};
        rows[2]=(mrow){"CIRCUIT",&g->save.track,TRACKS,track_names};
        rows[3]=(mrow){"TOURS",&g->save.laps_i,LAP_CHOICES,lap_names};
        rows[4]=(mrow){"MUSIQUE",&g->save.music,2,onoff};
        rows[5]=(mrow){"SONS",&g->save.sound,2,onoff};
        rows[6]=(mrow){"QUITTER",0,0,0};
        menu_layout(&g->m,7,12,44,150);
        int c=menu_input(&g->m,rows,a);
        if(c==-2){
            if(g->save_path)save_write(&g->save,g->save_path);
            if(g->track_loaded!=g->save.track||r->ship!=g->save.ship){int keep=g->m.sel;game_title(g,w);g->m.sel=keep;}
        }
        if(c==0){if(g->save_path)save_write(&g->save,g->save_path);game_start_race(g,w);}
        if(c==6)g_quit=1;
        if(a->back)g->m.sel=6;          /* B or Escape points at QUITTER; it never leaves by itself */
        menu_draw(px,stride,&g->m,rows,frame);
        int ix=W-128;dim(px,stride,ix-6,44,128,128);
        text(px,stride,ix,48,ship_names[g->save.ship],0xffff,1);
        stat_bars(px,stride,ix,62,g->save.ship);
        int tl=g->save.track,ll=g->save.laps_i;
        text(px,stride,ix,124,"RECORDS",0xffe0,1);
        fmt_time(b,sizeof b,g->save.best_time[tl][ll]);char bb[60];snprintf(bb,sizeof bb,"TEMPS %s",b);text(px,stride,ix,136,bb,0xbdf7,1);
        fmt_time(b,sizeof b,g->save.best_lap[tl][ll]);snprintf(bb,sizeof bb,"TOUR  %s",b);text(px,stride,ix,148,bb,0xbdf7,1);
        snprintf(bb,sizeof bb,"SCORE %d",g->save.best_score[tl][ll]);text(px,stride,ix,160,bb,0xbdf7,1);
        rect(px,stride,0,H-16,W,16,0x18e3);
        text_c(px,stride,W/2,H-12,"TOUCHE UNE LIGNE  -  OU + POUR CHANGER",0x8410,1);
        return;
    }
    hud(px,stride,g,t,frame);
    if(g->state==ST_COUNT){
        int c=(int)ceilf(g->count_t-.6f);
        if(c>0){snprintf(b,sizeof b,"%d",c);text_c(px,stride,W/2,H/2-30,b,0xffe0,6);}
        text_c(px,stride,W/2,H/2+22,track_names[g->save.track],0xffff,2);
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
        dim(px,stride,W/2-120,26,240,H-58);
        text_c(px,stride,W/2,32,r->dead?"VAISSEAU DETRUIT":"ARRIVEE",r->dead?0xf800:0xf4a6,2);
        int y=54;
        for(int i=0;i<r->laps&&i<MAX_LAPS;i++){
            char tb[16];fmt_time(tb,sizeof tb,i<r->lap?r->lap_time[i]:0.f);
            snprintf(b,sizeof b,"TOUR %d   %s",i+1,tb);
            text_c(px,stride,W/2,y,b,(r->lap_time[i]>0&&r->lap_time[i]==r->best_lap)?0xffe0:0xffff,1);y+=11;
        }
        char tb[16];fmt_time(tb,sizeof tb,r->dead?0.f:r->time);snprintf(b,sizeof b,"TOTAL    %s",tb);text_c(px,stride,W/2,y+2,b,0xffff,1);y+=14;
        snprintf(b,sizeof b,"SCORE %d   CERCEAUX %d/%d",r->score,r->rings,r->ring_total);text_c(px,stride,W/2,y,b,0xbdf7,1);y+=12;
        if(g->new_record&&((frame/12u)&1u))text_c(px,stride,W/2,y,"NOUVEAU RECORD",0xffe0,1);
        static mrow rows[2];rows[0]=(mrow){"REJOUER",0,0,0};rows[1]=(mrow){"MENU PRINCIPAL",0,0,0};
        menu_layout(&g->m,2,W/2-80,H-72,160);
        int c=menu_input(&g->m,rows,a);
        if(c==0)game_start_race(g,w);
        if(c==1||a->back)game_title(g,w);
        if(g->state==ST_RESULT)menu_draw(px,stride,&g->m,rows,frame);
    }
}

#ifdef SCARAB_HOST
/* ── Host test: the rules, the meshes, the sound, the save, real frames ── */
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
int main(int argc,char **argv){
    const char *dir=argc>1?argv[1]:NULL;
    static track trk;static landscape land;static bend bd;background_ctx ctx={0};
    assets a={0};CHECK(assets_open(&a),1,"meshes");
    for(int i=0;i<SHIPS;i++)CHECK(!a.ship[i]->open,2,"ship %d is not closed",i);
    /* every circuit, every ship, autopilot over 3 laps */
    for(int t=0;t<TRACKS;t++){
        track_build(&trk,t);
        float kmax=0;for(int i=0;i<trk.n;i++)kmax=fmaxf(kmax,fabsf(trk.k[i]));
        int rings=0;for(int i=0;i<trk.nit;i++)rings+=trk.it[i].kind==IT_RING;
        CHECK(fabsf(trk.head[trk.n]-6.28318530718f)<1e-3f||fabsf(trk.head[trk.n]+6.28318530718f)<1e-3f,3,"track %d turns %.3f",t,(double)trk.head[trk.n]);
        CHECK(rings>=20,4,"track %d has %d rings",t,rings);
        for(int sh=0;sh<SHIPS;sh++){
            race r;race_reset(&r,&trk,sh,3);
            for(int i=0;i<120*400&&!r.done;i++){race_tick(&r,&trk,autopilot(&r,&trk));r.events=0;}
            printf("  %-12s %-12s L=%4.0f kmax=%.4f  time %6.1fs  rings %3d/%3d  shield %3.0f  score %5d\n",
                track_names[t],ship_names[sh],(double)trk.L,(double)kmax,(double)r.time,r.rings,r.ring_total,(double)r.shield,r.score);
            CHECK(r.done&&!r.dead&&r.lap==3,5,"track %d ship %d did not finish",t,sh);
            CHECK(r.rings*2>=r.ring_total,6,"track %d ship %d took %d of %d rings",t,sh,r.rings,r.ring_total);
        }
    }
    /* a hit costs shield, a hoop pays */
    track_build(&trk,0);
    {race r;race_reset(&r,&trk,0,3);
     int ri=-1;for(int i=0;i<trk.nit;i++)if(trk.it[i].kind==IT_ROCK){ri=i;break;}
     CHECK(ri>=0,7,"no rock");
     r.s=trk.it[ri].s-.01f;r.z=trk.it[ri].lat;r.next=ri;r.speed=20.f;race_tick(&r,&trk,(controls){0});
     CHECK(r.shield<100.f,8,"rock did no harm");
     race_reset(&r,&trk,0,3);
     int gi=-1;for(int i=0;i<trk.nit;i++)if(trk.it[i].kind==IT_RING){gi=i;break;}
     r.s=trk.it[gi].s-.01f;r.z=trk.it[gi].lat;r.next=gi;r.speed=20.f;race_tick(&r,&trk,(controls){0});
     CHECK(r.rings==1&&r.score==100&&r.got[gi],9,"ring not taken");}
    /* the save survives a round trip, and a file from nowhere is refused */
    {save_data s,t2;save_defaults(&s);s.ship=2;s.track=3;s.laps_i=1;s.music=0;s.best_time[3][1]=83.25f;s.best_lap[3][1]=20.5f;s.best_score[3][1]=4321;
     char p[512];snprintf(p,sizeof p,"%s/scarab_save.txt",dir?dir:".");
     CHECK(save_write(&s,p),10,"save write");CHECK(save_read(&t2,p),11,"save read");
     CHECK(t2.ship==2&&t2.track==3&&t2.laps_i==1&&t2.music==0&&fabsf(t2.best_time[3][1]-83.25f)<1e-3f&&t2.best_score[3][1]==4321,12,"save content");
     FILE *f=fopen(p,"w");fputs("ship 9\ntrack -4\n",f);fclose(f);
     CHECK(!save_read(&t2,p)&&t2.ship==0&&t2.track==0,13,"bad save accepted");remove(p);}
    /* the synthesiser makes sound, bounded, with music and effects */
    {synth_init(&g_syn);static int16_t buf[SR*2];g_syn.theme=TH_TUNNEL;snd_engine(300,.6f,.4f,.2f);snd_ring(3);snd_crash();snd_fanfare();
     synth_render(&g_syn,buf,SR*2);int peak=0;long nz=0;
     for(int i=0;i<SR*2;i++){int v=abs(buf[i]);if(v>peak)peak=v;nz+=v>200;}
     CHECK(peak>3000&&peak<=22000&&nz>SR/2,14,"sound peak %d active %ld",peak,nz);}
    /* real frames: each circuit racing, and the screens */
    e3d_t *e=e3d_create(W,H,1);uint16_t *px=malloc((W+8)*H*2);CHECK(e&&px,15,"renderer");
    world w={e,&a,&trk,&land,&bd,&ctx,0};
    e3d_set_background_rows(e,background,&ctx);e3d_set_focal(e,F);
    game g;memset(&g,0,sizeof g);save_defaults(&g.save);g.track_loaded=-1;
    static const char *names[TRACKS]={"race_canyon","race_foret","race_ocean","race_tunnel"};
    actions none={0};
    for(int t=0;t<TRACKS;t++){
        g.save.track=t;g.save.ship=t%SHIPS;game_start_race(&g,&w);
        g.state=ST_RACE;g.r.started=true;
        for(int i=0;i<60*7;i++){race_tick(&g.r,&trk,autopilot(&g.r,&trk));g.r.events=0;}
        for(int i=0;i<(W+8)*H;i++)px[i]=0x1234;
        game_frame(&g,&w,&none,1.f/60.f,px,W+8,(unsigned)(100+t));
        CHECK(e3d_get_stats(e)->tris_drawn>0,16,"nothing drawn");
        for(int y=0;y<H;y++)for(int x=W;x<W+8;x++)CHECK(px[y*(W+8)+x]==0x1234,17,"stride written");
        printf("  frame %-12s objects %3d  tris %4d\n",names[t],e3d_get_stats(e)->objects,e3d_get_stats(e)->tris_drawn);
        CHECK(snapshot(dir,names[t],px,W+8),18,"snapshot");
    }
    g.save.track=0;g.save.ship=0;game_title(&g,&w);game_frame(&g,&w,&none,1.f/60.f,px,W+8,7);CHECK(snapshot(dir,"title",px,W+8),18,"snapshot");
    game_start_race(&g,&w);game_frame(&g,&w,&none,.5f,px,W+8,8);CHECK(snapshot(dir,"countdown",px,W+8),18,"snapshot");
    g.state=ST_RACE;for(int i=0;i<60*4;i++){race_tick(&g.r,&trk,autopilot(&g.r,&trk));g.r.events=0;}
    g.state=ST_PAUSE;game_frame(&g,&w,&none,1.f/60.f,px,W+8,9);CHECK(snapshot(dir,"pause",px,W+8),18,"snapshot");
    /* a tap on QUITTER LE JEU in the pause menu asks to leave */
    {actions tap={0};tap.tap=true;tap.tx=W/2;tap.ty=72+4*19+2;g_quit=0;game_frame(&g,&w,&tap,1.f/60.f,px,W+8,9);
     CHECK(g_quit==1,19,"pause menu cannot quit");g_quit=0;}
    for(int i=0;i<120*400&&!g.r.done;i++){race_tick(&g.r,&trk,autopilot(&g.r,&trk));g.r.events=0;}
    g.save_path=NULL;game_finish(&g);game_frame(&g,&w,&none,1.f/60.f,px,W+8,10);CHECK(snapshot(dir,"result",px,W+8),18,"snapshot");
    {actions tap={0};tap.tap=true;tap.tx=40;tap.ty=44+6*19+2;game_title(&g,&w);g_quit=0;game_frame(&g,&w,&tap,1.f/60.f,px,W+8,9);
     CHECK(g_quit==1,20,"title menu cannot quit");}
    printf("SCARAB X-9 v0.3: %d circuits x %d ships finish 3 laps, hoops, rocks, save, sound, menus and frames OK\n",TRACKS,SHIPS);
    assets_close(&a);e3d_destroy(e);free(px);return 0;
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
    world w={e,&a,&trk,&land,&bd,&ctx,0};
    mkdir("/sd/data",0777);mkdir(DATA_DIR,0777);
    save_read(&g.save,SAVE_PATH);g.save_path=SCARAB_BENCH?NULL:SAVE_PATH;g.track_loaded=-1;
    audio=audio_start();
    papp_input_flush();
    input_state in={0};
    sample row={0};
#if SCARAB_BENCH
    /* 150 frames on each circuit, two race ticks a frame, the autopilot driving */
    int bench_track=0,bench_frames=0;
    g.save.track=0;g.save.ship=0;g.save.laps_i=0;game_start_race(&g,&w);g.state=ST_RACE;g.r.started=true;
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
        controls c=autopilot(&g.r,&trk);act.steer=c.steer;act.boost=c.boost;
        if(g.r.done){race_reset(&g.r,&trk,g.save.ship,3);g.r.started=true;}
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
        row.n++;row.track=g.save.track;row.time+=p1-start;row.geo+=st->t_geom_us;row.raster+=st->t_raster_us;row.submit+=p1-p0;row.tris+=st->tris_drawn;row.objs+=st->objects;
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
            fprintf(f,"version=0.3\nframes=%u\ntrack=%d\nlap=%d\nrings=%d\nscore=%d\naudio_started=%d\nchip_rev=%d\ncomplete=%d\n",
                frames,g.save.track,g.r.lap,g.r.rings,g.r.score,audio,papp_chip_rev(),rc==0&&(!SCARAB_BENCH||frames==600));
            fclose(f);
        }
    }
    if(!SCARAB_BENCH)save_write(&g.save,SAVE_PATH);
done:
    if(audio)audio_stop();
    if(logs)papp_free(logs);
    if(e)e3d_destroy(e);
    assets_close(&a);p4g_papp_close(&d);
    return rc;
}
#endif
