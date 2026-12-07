/* Host ABI double models sealed slots, validates sources and computes Q40. */
#include "../prj4_resident.h"
#include "fixed_model.h"
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
static struct prj4_r_state state;
static uint8_t *slots[126];
struct tensor {const char *name;unsigned L,R,ofs,packed;const char *sha;};
static const struct tensor cat[]={
#include "../catalog.inc"
};
static unsigned reads,commands,copy_queries;
static uint64_t copy_total=321; /* Nonzero starting value tests subtraction. */
unsigned qa_queries(void){return copy_queries;}
static int64_t scores[4096];
static int fault;
void qa_fault(int code){fault=code;}
unsigned qa_reads(void){return reads;}
unsigned qa_commands(void){return commands;}
int r4_open(void){return 79;}
int r4_close(int fd){(void)fd;for(unsigned i=0;i<126;i++){free(slots[i]);slots[i]=0;}return 0;}
static int bad(int e){errno=e;return -1;}
int r4_ioctl(int fd,unsigned long cmd,void *arg)
{
    if(fd!=79)return bad(EBADF);
    if(cmd==PRJ4_GET_COPY_TOTAL){
        copy_queries++;
        if(getenv("MOCK_MISSING_COPY") || fault==8)return bad(ENOTTY);
        *(__u64*)arg=fault==6?copy_total+17:fault==7?1:copy_total;
        return 0;
    }
    if(cmd==PRJ4_INFO){
        *(struct prj4_info*)arg=(struct prj4_info){.abi=1,.workers=4,.max_rows=4096,.leaf_cap=PRJ4_LEAF_CAP,.pl_hz=200000000};
        return 0;
    }
    if(cmd==PRJ4_R_BEGIN){state=(struct prj4_r_state){.epoch=701};*(struct prj4_r_state*)arg=state;return 0;}
    if(cmd==PRJ4_R_LOAD){
        struct prj4_r_load *l=arg;
        if(!state.epoch || state.sealed || l->epoch!=state.epoch || l->slot>=126 || slots[l->slot])return bad(EINVAL);
        const struct tensor *t=&cat[l->slot];
        if(l->rows!=t->R || l->blocks!=t->L || l->gguf_offset!=t->ofs)return bad(EINVAL);
        size_t bytes=34*t->R*t->L;
        slots[l->slot]=malloc(bytes);if(!slots[l->slot])return bad(ENOMEM);
        memcpy(slots[l->slot],(void*)(uintptr_t)l->weight,bytes);
        copy_total+=bytes;state.load_weight_user_bytes+=bytes;state.slots_loaded++;return 0;
    }
    if(cmd==PRJ4_R_SEAL){
        if(((struct prj4_r_state*)arg)->epoch!=state.epoch || state.slots_loaded!=126 || state.load_weight_user_bytes!=PRJ4_R_BYTES)
            return bad(EINVAL);
        state.sealed=1;*(struct prj4_r_state*)arg=state;return 0;
    }
    struct prj4_job *j;const uint8_t *weight;
    if(cmd==PRJ4_R_RUN){
        struct prj4_r_run *r=arg;
        if(!state.sealed || r->epoch!=state.epoch || r->slot>=126 || r->spin_us>PRJ4_R_MAX_SPIN_US ||
           r->job.weights || cat[r->slot].L!=r->job.blocks || cat[r->slot].R!=r->job.rows)return bad(EINVAL);
        j=&r->job;weight=slots[r->slot];state.resident_runs++;r->state=state;
        if(fault==4)r->state.warm_weight_user_bytes=1;
    }else if(cmd==PRJ4_SUBMIT && !state.sealed){j=arg;weight=(void*)(uintptr_t)j->weights;}
    else return bad(ENOTTY);
    unsigned stride=34*j->blocks;
    if(!weight || !j->activation || j->batch!=1 || j->rows>4096)return bad(EINVAL);
    if(fault==9 && cmd==PRJ4_SUBMIT){memcpy(scores,weight,17);copy_total+=17;return bad(EFAULT);}
    /* The real kernel calls copy_from_user for each shard. Count actual bytes
     * copied independently of the provider's job geometry. */
    unsigned done=0;
    for(unsigned p=0;p<4;p++){
        struct prj4_child *c=&j->child[p];
        unsigned n=(j->rows/2/4+(p<j->rows/2%4))*2;
        c->first=done;c->count=n;c->status=2;c->cycles=n*2;
        c->act_beats=(stride+15)/16;c->weight_beats=(n*stride+15)/16;
        c->bytes=16*(c->weight_beats+c->act_beats);
        c->rows_done=c->emitted=n;c->write_bytes=n*8;c->b_responses=(n+31)/32;
        uint8_t *tmp=NULL;
        const uint8_t *shard=weight+stride*done;
        if(cmd==PRJ4_SUBMIT){
            tmp=malloc(stride*n);if(!tmp)return bad(ENOMEM);
            memcpy(tmp,shard,stride*n);copy_total+=stride*n;shard=tmp;
        }
        for(unsigned r=0;r<n;r++)
            if(fc_q40(shard+stride*r,(void*)(uintptr_t)j->activation,j->blocks,scores+done+r))return bad(ERANGE);
        free(tmp);
        done+=n;
    }
    if(done!=j->rows)return bad(EINVAL);
    j->launched_mask=j->completed_mask=j->valid_mask=15;
    j->command_ns=42;j->stage_ns=10;
    if(fault==1)j->child[2].weight_beats--;
    if(fault==2)j->completed_mask=7;
    commands++;
    return fault==5?bad(EIO):0;
}
ssize_t r4_read(int fd,void *dest,size_t len)
{
    if(fd!=79)return bad(EBADF);
    reads++;memcpy(dest,scores,len);return fault==3?(ssize_t)len-1:(ssize_t)len;
}
