/* Single-context frozen Gemma benchmark, original worker pool and barriers. */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
#define FFN_CAP 8192
#define FFN_THREADS 4
struct ffn_sample {
    uint64_t begin, q_begin, q_end, dot_begin, end;
    int layer, projection, phase, k, n, m, wtype;
};
static struct ffn_sample ffn_samples[FFN_THREADS][FFN_CAP];
static unsigned ffn_counts[FFN_THREADS];
static _Thread_local struct ffn_sample *ffn_active;
static bool ffn_enabled;
static const char *const ffn_names[] = {"gate", "up", "down"};
static const char *const ffn_phases[] = {"unset", "warmup", "prefill", "decode"};
static uint64_t ffn_now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC_RAW,&t)) abort();
    return (uint64_t)t.tv_sec*UINT64_C(1000000000)+(uint64_t)t.tv_nsec;
}
__attribute__((constructor)) static void ffn_init(void) {
    const char *s=getenv("GEMMA_FFN_PROFILE");
    ffn_enabled=s && !strcmp(s,"1");
}
static void ffn_enter(struct ggml_compute_params *p, struct ggml_tensor *dst) {
    if (!ffn_enabled || dst->op!=GGML_OP_MUL_MAT) return;
    const struct ggml_tensor *w=dst->src[0];
    const char *name=w->name;
    if (strncmp(name,"blk.",4)) return;
    const char *c=name+4;
    if (*c<'0'||*c>'9') return;
    int layer=0;
    while (*c>='0'&&*c<='9') layer=10*layer+(*c++-'0');
    int which;
    if (!strcmp(c,".ffn_gate.weight")) which=0;
    else if (!strcmp(c,".ffn_up.weight")) which=1;
    else if (!strcmp(c,".ffn_down.weight")) which=2;
    else return;
    if (p->nth!=FFN_THREADS || layer>=18 || ffn_counts[p->ith]>=FFN_CAP) abort();
    struct ffn_sample *e=&ffn_samples[p->ith][ffn_counts[p->ith]++];
    const char *phase=getenv("KHH_PHASE");
    for(int i=1;i<=3;i++) if(phase && !strcmp(phase,ffn_phases[i])) e->phase=i;
    e->k=w->ne[0]; e->n=w->ne[1]; e->m=dst->src[1]->ne[1];
    e->layer=layer; e->projection=which; e->wtype=(int)w->type;
    ffn_active=e; e->begin=ffn_now();
}
static void ffn_exit(void) {
    if (ffn_active) {ffn_active->end=ffn_now(); ffn_active=NULL;}
}
__attribute__((destructor)) static void ffn_report(void) {
    if (!ffn_enabled) return;
    for(int t=1;t<FFN_THREADS;t++) if(ffn_counts[t]!=ffn_counts[0]) abort();
    for(unsigned i=0;i<ffn_counts[0];i++) {
        struct ffn_sample *r=&ffn_samples[0][i];
        fprintf(stderr,"GEMMA_FFN i=%u phase=%s weight=blk.%d.ffn_%s.weight K=%d N=%d M=%d type=%s",
                i,ffn_phases[r->phase],r->layer,ffn_names[r->projection],r->k,r->n,r->m,ggml_type_name(r->wtype));
        for(unsigned t=0;t<FFN_THREADS;t++) {
            struct ffn_sample *e=&ffn_samples[t][i];
            if(e->phase!=r->phase || e->layer!=r->layer || e->projection!=r->projection ||
               e->k!=r->k || e->n!=r->n || e->m!=r->m || !e->begin || e->end<e->begin) abort();
            fprintf(stderr," t%u=%llu,%llu,%llu,%llu,%llu",t,(unsigned long long)e->begin,
                (unsigned long long)e->q_begin,(unsigned long long)e->q_end,
                (unsigned long long)e->dot_begin,(unsigned long long)e->end);
        }
        fputc('\n',stderr);
    }
}
