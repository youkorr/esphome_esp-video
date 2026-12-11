/* SCARAB X-9 sound: a synthesiser, no recordings.
 *
 * The shape follows Gil Tal's Space Karting / Gorgewing synth (MIT): a
 * thread writes small blocks to the launcher's stream, so playback paces it
 * and the game's frame rate never shows in the sound -- v0.1 wrote one
 * frame's worth of samples per frame, which is what made it sound wrong:
 * every slow frame was a gap, every fast one a pile-up.
 *
 * Three layers: the engine (a turbine whine that follows the speed, a roar
 * of filtered noise when boosting, a rumble off the road), one-shot effects
 * (sweeps of square, triangle, noise or a falling rumble), and music: a
 * bass line, an arpeggio and a hi-hat on sixteen steps, one tune per theme.
 * synth_render() is plain C so the host test can listen to it too. */
#define SR 22050
enum {WAVE_SQUARE,WAVE_TRI,WAVE_NOISE,WAVE_RUMBLE};
typedef struct {int left,delay,total;float ph,f,fmul,vol,lp;int wave;} voice;
#define NVOICES 12
typedef struct {
    voice v[NVOICES];
    uint32_t noise;
    float eng_f,eng_vol,roar_vol,rumble_vol;     /* set by the game */
    float ef,ev,rv,uv,eph,lp1,lp2,hp,ulp;        /* their smoothed values */
    int theme,music_on,sound_on;float music_vol;
    int step;long step_left;float bph,aph,blp;float bass_f,arp_f;int hat_left;
} synth;
static synth g_syn;
static float midi_hz(int n){return 440.f*powf(2.f,(n-69)/12.f);}
/* one bar per chord, four chords: root note and minor (1) or major (0) */
static const struct {int bpm;int root[4];int minor[4];} tunes[THEMES]={
    [TH_DESERT]={112,{57,53,48,55},{1,0,0,0}},     /* A minor, F, C, G */
    [TH_FOREST]={120,{50,57,59,55},{0,0,1,0}},     /* D, A, B minor, G */
    [TH_OCEAN]={104,{52,61,57,59},{0,1,0,0}},      /* E, C# minor, A, B */
    [TH_TUNNEL]={138,{54,50,57,52},{1,0,0,0}},     /* F# minor, D, A, E */
};
static void synth_init(synth *s){memset(s,0,sizeof *s);s->noise=0x1234567u;s->ef=300.f;s->music_on=1;s->sound_on=1;s->music_vol=1.f;}
static void synth_sfx_at(synth *s,float f0,float f1,int ms,int wave,float vol,int delay_ms){
    int best=0;
    for(int i=0;i<NVOICES;i++){if(s->v[i].left==0&&s->v[i].delay==0){best=i;break;}if(s->v[i].left<s->v[best].left)best=i;}
    voice *v=&s->v[best];int n=SR*ms/1000;
    v->total=v->left=n>0?n:1;v->delay=SR*delay_ms/1000;v->ph=0;v->lp=0;v->f=f0;
    v->fmul=powf(f1/f0,1.f/(float)v->total);v->vol=vol;v->wave=wave;
}
static float clampf1(float x){return x<-1.f?-1.f:x>1.f?1.f:x;}
static void synth_render(synth *s,int16_t *out,int n){
    const int spb=SR*60/(tunes[s->theme].bpm*4);           /* samples per sixteenth */
    for(int i=0;i<n;i++){
        s->ef+=(s->eng_f-s->ef)*.0015f;s->ev+=(s->eng_vol-s->ev)*.002f;
        s->rv+=(s->roar_vol-s->rv)*.002f;s->uv+=(s->rumble_vol-s->uv)*.004f;
        s->noise=s->noise*1664525u+1013904223u;
        float nz=(float)(int32_t)s->noise*(1.f/2147483648.f);
        /* engine: a triangle and its octave, the turbine's roar, the rumble */
        s->eph+=s->ef*(1.f/SR);if(s->eph>=1.f)s->eph-=1.f;
        float tri=s->eph<.5f?4.f*s->eph-1.f:3.f-4.f*s->eph;
        float p2=s->eph*2.f;p2-=floorf(p2);float tri2=p2<.5f?4.f*p2-1.f:3.f-4.f*p2;
        float acc=(tri*.7f+tri2*.3f)*s->ev*.30f;
        s->lp1+=(nz-s->lp1)*.10f;s->lp2+=(s->lp1-s->lp2)*.10f;
        acc+=s->lp2*s->rv*2.4f;
        s->hp+=(nz-s->hp)*.5f;acc+=(nz-s->hp)*s->rv*.08f;
        s->ulp+=(nz-s->ulp)*.03f;acc+=s->ulp*s->uv*3.f;
        /* music */
        if(s->music_on){
            if(s->step_left<=0){
                s->step=(s->step+1)&63;s->step_left=spb;
                int bar=s->step>>4,st=s->step&15;
                int root=tunes[s->theme].root[bar],mn=tunes[s->theme].minor[bar];
                static const int bassline[16]={0,0,12,0,0,7,12,0,0,0,12,0,7,0,12,7};
                s->bass_f=midi_hz(root-12+bassline[st]);
                int third=mn?3:4;int arp[4]={0,third,7,12};
                s->arp_f=midi_hz(root+12+arp[st&3]+(st>=8?12:0));
                s->hat_left=(st&1)?SR/90:SR/40;
            }
            s->step_left--;
            s->bph+=s->bass_f*(1.f/SR);if(s->bph>=1.f)s->bph-=1.f;
            float bq=s->bph<.5f?1.f:-1.f;s->blp+=(bq-s->blp)*.08f;
            float env=(float)s->step_left/spb;env=env*env;
            s->aph+=s->arp_f*(1.f/SR);if(s->aph>=1.f)s->aph-=1.f;
            float at=s->aph<.5f?4.f*s->aph-1.f:3.f-4.f*s->aph;
            float hat=0;if(s->hat_left>0){s->hat_left--;hat=(nz-s->hp)*(float)s->hat_left/(SR/40);}
            acc+=(s->blp*.16f+at*.09f*(.35f+.65f*env)+hat*.05f)*s->music_vol;
        }
        for(int k=0;k<NVOICES;k++){
            voice *v=&s->v[k];
            if(!v->left)continue;
            if(v->delay){v->delay--;continue;}
            float e=(float)v->left/(float)v->total;e=e*(2.f-e);
            float smp;
            if(v->wave==WAVE_SQUARE)smp=v->ph<.5f?1.f:-1.f;
            else if(v->wave==WAVE_TRI)smp=v->ph<.5f?4.f*v->ph-1.f:3.f-4.f*v->ph;
            else if(v->wave==WAVE_NOISE)smp=nz;
            else{float a=v->f*(6.28318530718f/SR);if(a<.002f)a=.002f;if(a>1.f)a=1.f;v->lp+=(nz-v->lp)*a;smp=v->lp*2.4f;}
            acc+=smp*v->vol*e;
            v->ph+=v->f*(1.f/SR);if(v->ph>=1.f)v->ph-=1.f;
            v->f*=v->fmul;v->left--;
        }
        out[i]=s->sound_on?(int16_t)(clampf1(acc)*22000.f):0;
    }
}
/* The game's side: what it asks for, by name. */
#ifdef SCARAB_HOST
static void snd_lock(void){}
static void snd_unlock(void){}
#else
static papp_mutex_t *g_snd_lock;
static void snd_lock(void){if(g_snd_lock)papp_mutex_lock(g_snd_lock);}
static void snd_unlock(void){if(g_snd_lock)papp_mutex_unlock(g_snd_lock);}
#endif
static void sfx(float f0,float f1,int ms,int wave,float vol,int delay){snd_lock();synth_sfx_at(&g_syn,f0,f1,ms,wave,vol,delay);snd_unlock();}
static void snd_engine(float f,float vol,float roar,float rumble){
    g_syn.eng_f=f;g_syn.eng_vol=vol;g_syn.roar_vol=roar;g_syn.rumble_vol=rumble;
}
static void snd_theme(int theme){snd_lock();if(g_syn.theme!=theme){g_syn.theme=theme;g_syn.step=63;g_syn.step_left=0;}snd_unlock();}
static void snd_ring(int chain){float f=660.f*powf(1.12246f,(float)(chain>5?5:chain));sfx(f,f*1.5f,90,WAVE_TRI,.30f,0);sfx(f*1.5f,f*2.f,120,WAVE_TRI,.22f,70);}
static void snd_pad(void){sfx(200.f,1600.f,380,WAVE_NOISE,.18f,0);sfx(330.f,990.f,300,WAVE_SQUARE,.06f,0);}
static void snd_crash(void){sfx(900.f,60.f,450,WAVE_RUMBLE,.75f,0);sfx(160.f,50.f,300,WAVE_SQUARE,.12f,0);}
static void snd_wall(void){sfx(500.f,80.f,180,WAVE_RUMBLE,.40f,0);}
static void snd_beep(bool go){if(go){sfx(880.f,880.f,380,WAVE_SQUARE,.16f,0);}else sfx(440.f,440.f,160,WAVE_SQUARE,.14f,0);}
static void snd_lap(void){sfx(523.f,523.f,110,WAVE_SQUARE,.12f,0);sfx(659.f,659.f,110,WAVE_SQUARE,.12f,110);sfx(784.f,784.f,220,WAVE_SQUARE,.12f,220);}
static void snd_fanfare(void){static const float n[6]={523,659,784,1047,784,1047};for(int i=0;i<6;i++)sfx(n[i],n[i],i==5?420:130,WAVE_SQUARE,.12f,i*130);}
static void snd_fail(void){sfx(392.f,196.f,600,WAVE_SQUARE,.12f,0);sfx(300.f,40.f,700,WAVE_RUMBLE,.5f,100);}
static void snd_pod(void){static const float n[4]={659,784,988,1319};for(int i=0;i<4;i++)sfx(n[i],n[i],70,WAVE_TRI,.20f,i*55);}
static void snd_fire(void){sfx(1400.f,300.f,260,WAVE_NOISE,.20f,0);sfx(880.f,220.f,240,WAVE_SQUARE,.08f,0);}
static void snd_boom(void){sfx(700.f,40.f,600,WAVE_RUMBLE,.85f,0);sfx(2000.f,200.f,250,WAVE_NOISE,.15f,0);}
static void snd_shield(void){sfx(1200.f,2400.f,160,WAVE_TRI,.20f,0);sfx(2400.f,1200.f,200,WAVE_TRI,.14f,150);}
static void snd_pass(void){sfx(880.f,1320.f,120,WAVE_SQUARE,.09f,0);}
static void snd_move(void){sfx(660.f,700.f,45,WAVE_SQUARE,.08f,0);}
static void snd_choose(void){sfx(784.f,784.f,60,WAVE_SQUARE,.10f,0);sfx(1175.f,1175.f,90,WAVE_SQUARE,.10f,60);}
#ifndef SCARAB_HOST
static papp_audio_stream_t *g_snd;static papp_thread_t *g_snd_thread;static volatile bool g_snd_quit;
static int audio_main(void *arg){
    (void)arg;static int16_t buf[256];
    while(!g_snd_quit&&!papp_exit_requested()){
        snd_lock();synth_render(&g_syn,buf,256);snd_unlock();
        papp_audio_write(g_snd,buf,256,100);
    }
    return 0;
}
static bool audio_start(void){
    synth_init(&g_syn);
    g_snd_lock=papp_mutex_create(false);
    papp_audio_cfg_t c={.rate=SR,.channels=1,.format=PAPP_AUDIO_S16,.latency_ms=60};
    g_snd=g_snd_lock?papp_audio_open(&c):NULL;
    papp_thread_cfg_t tc={.name="scarab_snd",.stack_size=4096,.prio=PAPP_PRIO_HIGH,.core=1};
    g_snd_thread=g_snd?papp_thread_create(audio_main,NULL,&tc):NULL;
    if(!g_snd_thread&&g_snd){papp_audio_close(g_snd);g_snd=NULL;}
    return g_snd_thread!=NULL;
}
static void audio_stop(void){
    if(g_snd_thread){g_snd_quit=true;papp_thread_join(g_snd_thread,1000,NULL);g_snd_thread=NULL;}
    if(g_snd){papp_audio_close(g_snd);g_snd=NULL;}
    if(g_snd_lock){papp_mutex_destroy(g_snd_lock);g_snd_lock=NULL;}
}
#endif
