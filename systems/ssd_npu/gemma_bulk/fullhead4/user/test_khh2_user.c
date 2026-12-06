/* ARM/Linux fake device, no board. Link with --wrap=open,mmap,ioctl,close.
   Check production packing / result validation on the full 178 MB geometry. */
#define _GNU_SOURCE
#include "khh2_user.h"
#include "khh2.h"
#include "../../driver/khb.h"
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#define R 65536U
#define B 680U
#define H 688U
#define W (R*B)
#define S (W+H)

static uint8_t *memory, *weights, activation[B];
static int scenario, command_count;
enum { GOOD, SMALL, OLD_DEVICE, ZERO_CYCLES, BAD_BYTES, BAD_ROWS, BAD_BEATS, BAD_XOR,
       BAD_ID, BAD_ORDER, BAD_TIE, DUP, BAD_MASK, BAD_FLAGS, FLAGS, FLAGS_BAD_BYTES,
       NO_FLAGS_ERANGE, HARD_ERROR, BAD_STATUS, ZERO_WALL, RANGE_WRONG };
int __wrap_open(const char *path, int flags, ...) {
    (void)flags;
    assert(!strcmp(path,KHB_DEVICE));
    return 99;
}
int __wrap_close(int fd) { assert(fd==99); return 0; }
void *__real_mmap(void *, size_t, int, int, int, off_t);
void *__wrap_mmap(void *addr, size_t len, int prot, int flags, int fd, off_t ofs) {
    assert(fd==99 && !addr && len==4*S && !ofs && flags==MAP_SHARED);
    memory=__real_mmap(NULL,len,prot,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    return memory;
}
int __wrap_ioctl(int fd, unsigned long op, ...) {
    assert(fd==99);
    va_list ap; va_start(ap,op);
    if (op==KHB_GET_INFO) {
        struct khb_info *i=va_arg(ap,struct khb_info*);
        *i=(struct khb_info){1, scenario==SMALL ? S : 4*S,
                             scenario==OLD_DEVICE ? KHB_DEVICE_ID : KHH2_DEVICE_ID, KHH2_FEATURES};
        va_end(ap); return 0;
    }
    assert(op==KHH2_HEAD);
    struct khh2_head *d=va_arg(ap,struct khh2_head*); va_end(ap);
    assert(d->rows==R && d->offset[0]==0 && d->offset[1]==S && d->offset[2]==2*S && d->offset[3]==3*S && d->reserved==0);
    ++command_count;
    d->status=2; d->cycles=S/16+2048; d->wall_ns=1;
    for (unsigned i=0;i<4;i++) {
        uint8_t *buf=memory+i*S;
        assert(!memcmp(buf,activation,B));
        for (unsigned j=B;j<H;j++) assert(!buf[j]);
        if (command_count==1) assert(!memcmp(buf+H,weights+i*W,W));
        uint32_t x=0;
        /* Test data has one nonzero weight byte per port at a distinct logical word lane. */
        for (unsigned j=0;j<B;j++) x^=(uint32_t)buf[j]<<(8*(j%4));
        x ^= (uint32_t)(i+1)<<(8*i);
        d->bytes[i]=S; d->byte_xor[i]=x;
        struct khh2_lane *l=&d->lane[i];
        l->rows=R;l->beats=S/16;l->valid_mask=15;
        for (unsigned j=0;j<4;j++) {l->id[j]=i*R+j;l->score[j]=123-(int)j;}
    }
    struct khh2_lane *l=&d->lane[3];
    switch(scenario) {
        case ZERO_CYCLES: d->cycles=S/16-1;break;
        case BAD_BYTES: --d->bytes[2];break;
        case BAD_ROWS: --l->rows;break;
        case BAD_BEATS: --l->beats;break;
        case BAD_XOR: d->byte_xor[3]^=1;break;
        case BAD_ID: l->id[0]=2;break;
        case BAD_ORDER: l->score[2]=1000;break;
        case BAD_TIE: l->score[1]=l->score[0]; l->id[1]=3*R; l->id[0]=3*R+1;break;
        case DUP: l->id[2]=l->id[0];break;
        case BAD_MASK: l->valid_mask=7;break;
        case BAD_FLAGS: l->flags=4;errno=ERANGE;return -1;
        case FLAGS_BAD_BYTES: --d->bytes[2]; /* fall through */
        case FLAGS: l->flags=1;l->valid_mask=0;errno=ERANGE;return -1;
        case NO_FLAGS_ERANGE: errno=ERANGE;return -1;
        case HARD_ERROR: errno=ETIMEDOUT;return -1;
        case BAD_STATUS: d->status=1;break;
        case ZERO_WALL: d->wall_ns=0;break;
        case RANGE_WRONG: d->offset[2]=0;break;
    }
    return 0;
}
int main(void) {
    struct khh2_reply out;
    weights=calloc(4,W);assert(weights);
    for (unsigned p=0;p<4;p++) weights[p*W+p]=p+1;
    for(unsigned j=0;j<B;j++)activation[j]=(uint8_t)(j*11);
    setenv("KHH_PHASE","prefill",1);
    assert(khh2_head_raw(weights,4*R,640,activation,&out)<0 && errno==EPROTO);
    setenv("KHH_PHASE","warmup",1);
    for (scenario=SMALL;scenario<=OLD_DEVICE;scenario++) assert(khh2_head_raw(weights,4*R,640,activation,&out)<0);
    scenario=GOOD;
    assert(!khh2_head_raw(weights,4*R,640,activation,&out));
    assert(out.id[0]==0 && out.id[4]==R && out.id[8]==2*R && out.id[12]==3*R && out.score_q40[15]==120);
    setenv("KHH_PHASE","decode",1);activation[5]^=17;
    int calls=command_count;
    assert(khh2_head_raw(weights+1,4*R,640,activation,&out)<0 && errno==ESTALE && command_count==calls);
    for(scenario=ZERO_CYCLES;scenario<=RANGE_WRONG;scenario++) {
        int rc=khh2_head_raw(weights,4*R,640,activation,&out);
        if(scenario==FLAGS) assert(rc==0 && out.flags[3]==1 && out.top_valid[3]==0);
        else assert(rc<0);
    }
    free(weights);
    puts("KHH2_FAKE_DEVICE_PASS staging, copy layout, arithmetic fallback, counter and ranking gates");
    return 0;
}
