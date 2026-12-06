/* Software-only independent Q40 full-head mock. Never in the production runtime. */
#include "../khh_user.h"
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

struct scale { int m,e; };
static struct scale unpack(const uint8_t *d) {
    unsigned h=(unsigned)d[0]+((unsigned)d[1]<<8);
    unsigned e=(h>>10)&31u, m=h&1023u;
    if(e==31) abort();
    struct scale s={ (int)(e? m+1024:m), e?(int)e-25:-24 };
    if(h&0x8000) s.m=-s.m;
    return s;
}
int khh_head_raw(const void *wp,uint32_t rows,uint32_t k,const void *ap,struct khh_reply *r) {
    if(rows!=262144 || k!=640) return -1;
    const char *failure=getenv("KHH_MOCK_FAULT");
    if(failure && !strcmp(failure,"transport")) return -1;
    const uint8_t *w=wp, *a=ap;
    struct scale xs[20];
    for(unsigned b=0;b<20;b++) xs[b]=unpack(a+34*b);
    for(unsigned p=0;p<2;p++) {
        for(unsigned j=0;j<4;j++) r->score_q40[p*4+j]=INT64_MIN;
        r->rows_done[p]=131072; r->beats_in[p]=5570603; r->top_valid[p]=15;
        if(failure && (!strcmp(failure,"ambiguous") || !strcmp(failure,"false_cert"))) {
            for(unsigned j=0;j<4;j++) {r->id[4*p+j]=131072*p+j; r->score_q40[4*p+j]=0;}
            if(!strcmp(failure,"false_cert") && p==0) r->score_q40[0]=INT64_C(1)<<59;
            continue;
        }
        for(unsigned row=131072*p;row<131072*(p+1);row++) {
            int64_t score=0;
            for(unsigned b=0;b<20;b++) {
                const uint8_t *wb=w+680u*row+34*b;
                const int8_t *q=(const int8_t*)wb+2, *x=(const int8_t*)a+34*b+2;
                int dot=0;
                for(unsigned j=0;j<32;j++) dot+=(int)q[j]*(int)x[j];
                struct scale ws=unpack(wb);
                int shift=ws.e+xs[b].e+40;
                __int128 term=(__int128)dot*ws.m*xs[b].m;
                if(shift<0) term >>= -shift;
                else term *= ((__int128)1<<shift);
                __int128 sum=score+term;
                if(sum<INT64_MIN||sum>INT64_MAX) return -1;
                score=(int64_t)sum;
            }
            for(unsigned j=0;j<4;j++) {
                unsigned i=p*4+j;
                if(score<=r->score_q40[i]) continue;
                for(unsigned t=p*4+3;t>i;t--) {r->id[t]=r->id[t-1];r->score_q40[t]=r->score_q40[t-1];}
                r->id[i]=row; r->score_q40[i]=score; break;
            }
        }
    }
    return 0;
}
