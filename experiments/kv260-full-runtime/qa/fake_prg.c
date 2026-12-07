/* Userspace PRG ioctl test double. A native board deliberately never loads this. */
#include "driver/pfl1_user.h"
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include "fixed_model.h"
static uint8_t *arena;
static const uint8_t *want_w,*want_a;
static unsigned want_l,want_r,want_b, mode;
void fc_expect(const uint8_t *w,const uint8_t *a,unsigned l,unsigned r,unsigned b,unsigned fail){
    want_w=w;want_a=a;want_l=l;want_r=r;want_b=b;mode=fail;
}
int pfl1_open(struct pfl1_context *c) {
    assert(!arena); c->info.buffer_bytes=64u<<20; c->fd=39;
    c->buffer=arena=calloc(1,c->info.buffer_bytes);assert(arena);return 0;
}
void pfl1_close(struct pfl1_context *c){free(c->buffer);arena=NULL;}
int test_ioctl(int fd,unsigned long cmd,...) {
    assert(fd==39 && cmd==PFL1_PROJECT);
    va_list ap;va_start(ap,cmd);struct pfl1_projection *j=va_arg(ap,struct pfl1_projection*);va_end(ap);
    const unsigned l=j->blocks;struct pfl1_run *r=&j->transfer.run;
    const unsigned n=r->rows,b=r->batch,row=34*l,astride=(row+15)&~15u,wspan=(row*n+15)&~15u;
    assert(want_l==l&&want_r==n&&want_b==b&&j->transfer.dma_mode==1);
    assert(!(r->offset&15)&&r->offset+astride*b+wspan<=(64u<<20));
    uint8_t *act=arena+r->offset,*weights=act+b*astride;
    for(unsigned t=0;t<b;t++){
        assert(!memcmp(act+t*astride,want_a+t*row,row));
        for(unsigned i=row;i<astride;i++)assert(act[t*astride+i]==0);
    }
    assert(!memcmp(weights,want_w,row*n));
    if(mode==1){errno=ETIMEDOUT;return -1;}
    int64_t *out=(void*)(uintptr_t)r->result_ptr;
    for(unsigned rr=0;rr<n;rr++)for(unsigned t=0;t<b;t++)assert(!fc_q40(weights+rr*row,act+t*astride,l,out+rr*b+t));
    r->stats=(struct pfl1_stats){.status=2,.cycles=1,.bytes=astride*b+wspan,.rows_done=n,.emitted=n*b,
        .act_beats=astride*b/16,.weight_beats=wspan/16,.result_bytes=8*n*b};
    j->transfer.write_bytes=8*n*b;j->transfer.b_responses=(8*n*b+255)/256;
    if(mode==2)r->stats.rows_done--;
    return 0;
}
