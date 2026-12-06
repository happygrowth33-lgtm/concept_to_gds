#include "khh2_merge.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

struct score { unsigned id; int64_t score; };
static int descending(const void *l, const void *r) {
    const struct score *a=l, *b=r;
    if (a->score != b->score) return a->score > b->score ? -1 : 1;
    return a->id < b->id ? -1 : a->id != b->id;
}
static uint32_t rng_state=0x102e5051;
static uint32_t sample(void) {
    rng_state=rng_state*1664525u+1013904223u;
    return rng_state;
}
int main(void) {
    struct khh2_reply r={0};
    bool winner[4]={0}, runner[4][4]={{0}};
    unsigned first, second;
    for (unsigned trial=0;trial<4096;trial++) {
        struct score all[16];
        for (unsigned p=0;p<4;p++) {
            struct score *block=all+4*p;
            r.rows_done[p]=KHH2_REPLY_PER_PORT;
            r.beats_in[p]=KHH2_REPLY_BEATS;
            r.top_valid[p]=15;
            for (unsigned j=0;j<4;j++) {
                /* Disjoint IDs within each bank, deliberately shuffled. */
                block[j].id=p*KHH2_REPLY_PER_PORT + 16384*j + sample()%16384;
                block[j].score=trial==0?INT64_MIN:(int64_t)(sample()>>20)%29-14;
            }
            qsort(block,4,sizeof *block,descending);
            for (unsigned j=0;j<4;j++) {
                r.id[4*p+j]=block[j].id;
                r.score_q40[4*p+j]=block[j].score;
            }
        }
        qsort(all,16,sizeof *all,descending);
        assert(khh2_global_top2(&r,&first,&second)==KHH2_RANKED);
        assert(r.id[first]==all[0].id && r.id[second]==all[1].id);
        winner[first/4]=true;
        runner[first/4][second/4]=true;
    }
    for(unsigned p=0;p<4;p++) {
        assert(winner[p]);
        for(unsigned q=0;q<4;q++) assert(runner[p][q]);
    }
    r.flags[0]=1;
    assert(khh2_global_top2(&r,&first,&second)==KHH2_FALLBACK);
    r.beats_in[3]--;
    assert(khh2_global_top2(&r,&first,&second)==KHH2_INVALID);
    r.beats_in[3]++;
    r.flags[0]=0;
    r.flags[2]=4;
    assert(khh2_global_top2(&r,&first,&second)==KHH2_INVALID);
    r.flags[2]=0;
    r.rows_done[2]--;
    assert(khh2_global_top2(&r,&first,&second)==KHH2_INVALID);
    r.rows_done[2]++;
    r.top_valid[1]=7;
    assert(khh2_global_top2(&r,&first,&second)==KHH2_INVALID);
    r.top_valid[1]=15;
    unsigned orig=r.id[12];
    r.id[12]=r.id[0];
    assert(khh2_global_top2(&r,&first,&second)==KHH2_INVALID);
    r.id[12]=orig;
    r.id[13]=orig;
    assert(khh2_global_top2(&r,&first,&second)==KHH2_INVALID);
    puts("4096 ordered board replies verified; all 16 winner/runner partition pairs, ties and malformed responses exercised");
}
