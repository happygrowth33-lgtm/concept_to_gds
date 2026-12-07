#define _POSIX_C_SOURCE 200809L
#include "driver/pfl1_user.h"
#include "projection_iface.h"
#include <errno.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
static struct pfl1_context ctx;
static int opened;
struct resident { const uint8_t *src; unsigned rows,blocks,offset; };
static struct resident cache[128];
static unsigned entries,used;
enum { SCRATCH=9*1024*1024 };
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static void cleanup(void){if(opened)pfl1_close(&ctx);}
int fc_submit_projection(const uint8_t *weight,const uint8_t *act,unsigned blocks,unsigned rows,unsigned b,
                         int64_t *out,struct fc_stats *s){
    if(!s||!weight||!act||!out||!blocks||blocks>64||!rows||rows>4096||!b||b>8){errno=EINVAL;return -1;}
    memset(s,0,sizeof(*s));
    const unsigned stride=34*blocks, astride=(stride+15)&~15u, raw=rows*stride, padded=(raw+15)&~15u;
    const unsigned bytes=8*astride+padded;
    const uint64_t t0=ns();
    if(!opened){if(pfl1_open(&ctx))return -1;opened=1;atexit(cleanup);}
    if(ctx.info.buffer_bytes<SCRATCH || bytes>SCRATCH){errno=ENOBUFS;return -1;}
    unsigned base=ctx.info.buffer_bytes-SCRATCH;
    bool found=false;
    for(unsigned i=0;i<entries;i++)if(cache[i].src==weight && cache[i].rows==rows && cache[i].blocks==blocks){
        base=cache[i].offset;found=true;break;
    }
    if(!found){
        if(entries<128 && used<=base && bytes<=base-used){
            base=used;used+=bytes;cache[entries++]=(struct resident){weight,rows,blocks,base};
        }
        memcpy(ctx.buffer+base+8*astride,weight,raw);
        if(raw!=padded)memset(ctx.buffer+base+8*astride+raw,0,padded-raw);
    }
    unsigned off=base+(8-b)*astride;
    for(unsigned t=0;t<b;t++){
        memcpy(ctx.buffer+off+t*astride,act+t*stride,stride);
        if(astride!=stride)memset(ctx.buffer+off+t*astride+stride,0,astride-stride);
    }
    s->pack_ns=ns()-t0;
    struct pfl1_projection j={.blocks=blocks,.transfer={.dma_mode=1,.run={.offset=off,.rows=rows,.batch=b,
        .row_count=rows,.token_count=b,.result_capacity=rows*b,.result_ptr=(uintptr_t)out}}};
    uint64_t t1=ns();
    if(ioctl(ctx.fd,PFL1_PROJECT,&j))return -1;
    s->ioctl_ns=ns()-t1;s->return_ns=j.transfer.result_copy_ns;
    const struct pfl1_stats *hw=&j.transfer.run.stats;
    if(hw->status!=2 || hw->result_words!=0 || hw->result_bytes!=8*rows*b || hw->bytes!=astride*b+padded ||
       hw->act_beats!=astride*b/16 || hw->weight_beats!=padded/16 || hw->rows_done!=rows || hw->emitted!=rows*b){
        errno=EPROTO;return -1;
    }
    s->flags=hw->flags|j.transfer.write_fault;s->cycles=hw->cycles;s->in_bytes=hw->bytes;
    s->out_bytes=j.transfer.write_bytes;s->b_responses=j.transfer.b_responses;
    return 0;
}
