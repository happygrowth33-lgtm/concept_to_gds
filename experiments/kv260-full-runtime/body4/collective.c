#define _POSIX_C_SOURCE 200809L
#include "driver/prj4.h"
#include "../projection_iface.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#ifdef FC_BODY_TEST
extern int test_open(const char *,int,...);
extern int test_close(int);
extern int test_ioctl(int,unsigned long,...);
extern ssize_t test_read(int,void*,size_t);
#define open test_open
#define close test_close
#define ioctl test_ioctl
#define read test_read
#endif
static int fd=-1;
static unsigned seq;
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static void cleanup(void){if(fd>=0)close(fd);}
static int init(void){
    fd=open(PRJ4_DEVICE,O_RDWR|O_CLOEXEC);
    if(fd<0)return -1;
    struct prj4_info info={0};
    if(ioctl(fd,PRJ4_INFO,&info) || info.abi!=PRJ4_ABI || info.workers!=4 ||
        info.max_rows!=4096 || info.leaf_cap!=PRJ4_LEAF_CAP || !info.pl_hz){
        close(fd);fd=-1;errno=EPROTO;return -1;
    }
    atexit(cleanup);return 0;
}
int fc_submit_body4(const char *name,const uint8_t *weight,const uint8_t *act,unsigned L,unsigned R,unsigned B,int64_t *out,struct fc_stats *s){
    if(!name || !weight || !act || !out || !s || B!=1 || (L!=20 && L!=32 && L!=64) || !R || R>4096){errno=EINVAL;return -1;}
    if(fd<0 && init())return -1;
    memset(s,0,sizeof(*s));
    struct prj4_job j={.weights=(uintptr_t)weight,.activation=(uintptr_t)act,.rows=R,.blocks=L,.batch=B};
    unsigned id=++seq;
    uint64_t t0=ns();
    if(ioctl(fd,PRJ4_SUBMIT,&j)<0){
        fprintf(stderr,"FC_BODY4_ERROR seq=%u tensor=%s errno=%d launched=%u completed=%u valid=%u\n",
            id,name,errno,j.launched_mask,j.completed_mask,j.valid_mask);return -1;
    }
    s->ioctl_ns=ns()-t0;s->pack_ns=j.stage_ns;
    unsigned pairs=(R+1)/2,q=pairs/4,m=pairs%4,mask=0,accepted=0,act_bytes=0,wt_bytes=0;
    for(unsigned p=0;p<4;p++){
        unsigned first=2*(p*q+(p<m?p:m)),take=2*(q+(p<m)),count=(first<R && take<R-first)?take:(first<R?R-first:0);
        const struct prj4_child *c=&j.child[p];
        if(!count){if(c->count || c->act_beats || c->weight_beats || c->write_bytes){errno=EPROTO;return -1;} continue;}
        unsigned a=(34*L+15)&~15u,w=(count*34*L+15)&~15u,out_beats=(8*count+15)/16;
        if(c->first!=first || c->count!=count || c->status!=2 || !c->cycles || c->bytes!=a+w ||
           c->rows_done!=count || c->emitted!=count || c->flags || c->act_beats!=a/16 ||
           c->weight_beats!=w/16 || c->write_bytes!=8*count || c->write_fault ||
           c->b_responses<(out_beats+15)/16 || c->b_responses>out_beats){errno=EPROTO;return -1;}
        mask|=1<<p;accepted+=count;act_bytes+=a;wt_bytes+=w;
        s->b_responses+=c->b_responses;s->in_bytes+=c->bytes;s->out_bytes+=c->write_bytes;
        if(c->cycles>s->cycles)s->cycles=c->cycles;
        fprintf(stderr,"FC_BODY4_CHILD seq=%u port=%u start=%u rows=%u cycles=%u input_bytes=%u act_read=%u weight_read=%u output_bytes=%u b_responses=%u\n",
             id,p,first,count,c->cycles,c->bytes,a,w,c->write_bytes,c->b_responses);
    }
    if(j.launched_mask!=mask || j.completed_mask!=mask || j.valid_mask!=mask || accepted!=R){errno=EPROTO;return -1;}
    t0=ns();ssize_t got=read(fd,out,8u*R);if(got!=(ssize_t)(8u*R)){if(got>=0)errno=EPROTO;return -1;}
    s->return_ns=ns()-t0;
    fprintf(stderr,"FC_BODY4 seq=%u tensor=%s blocks=%u rows=%u mask=%u act_read=%u weight_read=%u input_stage_bytes=%u output_bytes=%u stage_ns=%llu command_ns=%llu read_ns=%llu\n",
       id,name,L,R,mask,act_bytes,wt_bytes,34*L*(R+1),s->out_bytes,(unsigned long long)j.stage_ns,(unsigned long long)j.command_ns,(unsigned long long)s->return_ns);
    return 0;
}
