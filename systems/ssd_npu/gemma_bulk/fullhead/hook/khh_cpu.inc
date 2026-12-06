#include "khh_user.h"
#include "q40_gate.c"
#include <dlfcn.h>

#define KHH_MAGIC 0x4b484831
#define KHH_ROWS 262144
#define KHH_PER 131072
#define KHH_BEATS 5570603
static const char *khh_phase_names[] = {"warmup","prefill","decode"};
static struct khh_stat { unsigned calls, cert, fallback, full_check, errors; } khh_stats[3];
static int (*khh_submit)(const void *,uint32_t,uint32_t,const void *,struct khh_reply *);
struct khh_trace { int phase; uint32_t first,second; int64_t lead,runner; uint64_t radius; int token; };
static struct khh_trace khh_traces[32];
static unsigned khh_trace_count;
static const void *khh_weights;
static uint16_t khh_M[20];
static bool khh_scales_ok;
static void khh_shutdown(void) {
    for(unsigned i=0;i<khh_trace_count;i++) {
        const struct khh_trace *t=&khh_traces[i];
        fprintf(stderr,"KHH_DECISION phase=%s first=%u second=%u lead_q40=%lld runner_q40=%lld radius_q40=%llu token=%d\n",
                khh_phase_names[t->phase],t->first,t->second,(long long)t->lead,
                (long long)t->runner,(unsigned long long)t->radius,t->token);
    }
    for (int p=0;p<3;p++) {
        const struct khh_stat *s=&khh_stats[p];
        fprintf(stderr,"KHH_HOOK phase=%s calls=%u certified=%u fallback=%u checked=%u errors=%u\n",
                khh_phase_names[p],s->calls,s->cert,s->fallback,s->full_check,s->errors);
    }
}
static void khh_prepare(const uint8_t *w) {
    if (!khh_submit) {
        khh_submit=(int (*)(const void *,uint32_t,uint32_t,const void *,struct khh_reply *))dlsym(RTLD_DEFAULT,"khh_head_raw");
        GGML_ASSERT(khh_submit != NULL);
        atexit(khh_shutdown);
    }
    if (w==khh_weights) return;
    memset(khh_M,0,sizeof(khh_M));
    khh_scales_ok=true;
    for (uint32_t r=0;r<KHH_ROWS;r++) {
        for (int b=0;b<20;b++) {
            uint16_t h;
            memcpy(&h,w+680*r+34*b,2);
            h &= 0x7fff;
            if (h >= 0x7c00) khh_scales_ok=false;
            if (h>khh_M[b]) khh_M[b]=h;
        }
    }
    khh_weights=w;
}
static int khh_choose(const void *w,const uint8_t *a,int *phase) {
    const char *name=getenv("KHH_PHASE");
    *phase=-1;
    for (int i=0;i<3;i++) if (name&&!strcmp(name,khh_phase_names[i])) *phase=i;
    GGML_ASSERT(*phase>=0);
    struct khh_stat *s=&khh_stats[*phase];
    khh_prepare(w);
    s->calls++;
    struct khh_reply r={0};
    if (khh_submit(w,KHH_ROWS,640,a,&r)!=0) { s->errors++; s->fallback++; return -1; }
    for (unsigned p=0;p<2;p++) {
        if(r.rows_done[p]!=KHH_PER || r.beats_in[p]!=KHH_BEATS) {
            s->errors++; s->fallback++; return -1;
        }
        if(r.flags[p]) { s->fallback++; return -1; }
        if(r.top_valid[p]!=15) { s->errors++; s->fallback++; return -1; }
        for (unsigned j=0;j<4;j++) {
            unsigned i=4*p+j;
            bool ok=r.id[i]>=p*KHH_PER && r.id[i]<(p+1)*KHH_PER;
            for(unsigned k=4*p;k<i;k++) if(r.id[k]==r.id[i]) ok=false;
            if (j && (r.score_q40[i]>r.score_q40[i-1] ||
                    (r.score_q40[i]==r.score_q40[i-1] && r.id[i]<r.id[i-1]))) ok=false;
            if (!ok) { s->errors++; s->fallback++; return -1; }
        }
    }
    unsigned i=r.score_q40[0]>=r.score_q40[4]?0:4;
    unsigned j=4-i;
    if(r.score_q40[i+1]>r.score_q40[j]) j=i+1;
    uint16_t dx[20];
    for(unsigned b=0;b<20;b++) memcpy(&dx[b],a+34*b,2);
    uint32_t token;
    uint64_t radius=0;
    q40_head_radius(khh_M,dx,&radius);
    bool certified=q40_head_winner(khh_scales_ok,KHH_ROWS,khh_M,dx,r.id[i],r.score_q40[i],r.id[j],r.score_q40[j],&token);
    if(khh_trace_count<sizeof(khh_traces)/sizeof(khh_traces[0])) {
        khh_traces[khh_trace_count++]=(struct khh_trace){*phase,r.id[i],r.id[j],r.score_q40[i],r.score_q40[j],
                                                        radius,certified?(int)token:-1};
    }
    if(certified) {
        s->cert++;
        return (int)token;
    }
    s->fallback++;
    return -1;
}
