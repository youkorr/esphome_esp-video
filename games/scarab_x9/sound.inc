/* Original SCARAB turbine and event synthesizer. No audio assets.
 * 22050 Hz S16 stereo, bounded integer arithmetic, no allocation per block. */
#define SOUND_RATE 22050u
#define SOUND_BLOCK 256u
typedef struct{
    uint32_t phase,high_phase,fx_phase,rng,fx_left,fx_total,fx_hz;
    int32_t low,amp;
    unsigned fx_kind;
} scarab_synth;
static int32_t sound_tri(uint32_t p){
    int32_t v=(int32_t)(p>>16);
    return v<32768?v*2-32768:98303-v*2;
}
static uint32_t sound_step(unsigned hz){
    return (uint32_t)(((uint64_t)hz<<32)/SOUND_RATE);
}
static void sound_event(scarab_synth *a,unsigned kind){
    a->fx_kind=kind;a->fx_phase=0;
    a->fx_total=a->fx_left=SOUND_RATE*(kind==2?300:kind==3?400:160)/1000;
    a->fx_hz=kind==2?125:kind==3?660:880;
}
static unsigned sound_render(scarab_synth *a,int16_t *pcm,unsigned n,float speed,bool boosting,bool done){
    unsigned hz=(unsigned)(130.f+speed*8.f),peak=0;
    uint32_t step=sound_step(hz),high=sound_step(hz*2+37),fx=sound_step(a->fx_hz);
    int target=done?0:boosting?10500:7200;
    for(unsigned i=0;i<n;i++){
        a->amp+=(target-a->amp)/64;
        a->phase+=step;a->high_phase+=high;
        a->rng=a->rng*1664525u+1013904223u;
        int32_t noise=(int32_t)(a->rng>>16)-32768;
        a->low+=(noise-a->low)/8;
        int32_t v=(sound_tri(a->phase)*a->amp)/32768+
                  (sound_tri(a->high_phase)*a->amp)/131072+
                  (a->low*a->amp)/65536;
        if(a->fx_left){
            a->fx_phase+=fx;
            int32_t env=(int32_t)(a->fx_left*6000u/a->fx_total);
            int32_t wave=a->fx_kind==2?a->low:sound_tri(a->fx_phase);
            v+=wave*env/32768;
            a->fx_left--;
        }
        if(v>24000)v=24000;if(v<-24000)v=-24000;
        unsigned av=(unsigned)(v<0?-v:v);if(av>peak)peak=av;
        pcm[i*2]=pcm[i*2+1]=(int16_t)v;
    }
    return peak;
}
