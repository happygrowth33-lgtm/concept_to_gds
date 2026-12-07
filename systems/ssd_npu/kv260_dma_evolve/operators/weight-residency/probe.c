// SPDX-License-Identifier: GPL-2.0-only
/* Host instrumentation for the unmodified driver's transfer and RUN paths.
 * CPU memory substitutes for DMA extents and a register double for four PL engines.
 * Two independent mappings of the original GGUF permit PROT_NONE on the exact
 * user range passed to LOAD while retaining an oracle for register validation. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include "prj4_resident.h"
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#define sha256_state CC_SHA256state_st
#define sha256_init(s) CC_SHA256_Init(s)
#define sha256_update(s,p,n) CC_SHA256_Update(s,p,(CC_LONG)(n))
#define sha256_final(s,p) CC_SHA256_Final(p,s)
#else
#include <openssl/sha.h>
#define sha256_state SHA256state_st
#define sha256_init(s) SHA256_Init(s)
#define sha256_update(s,p,n) SHA256_Update(s,p,n)
#define sha256_final(s,p) SHA256_Final(p,s)
#endif
typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
#define R_PER_LAYER 7U
#define R_LAYERS 18U
#define PRJ4_DEADLINE_NS 2000000000ULL
#define U64_MAX UINT64_MAX
#define WARN_ON(x) (x)
#define __user
#define BIT(x) (1U<<(x))
#define ALIGN(x,a) (((x)+(a)-1)&~((a)-1))
#define DIV_ROUND_UP(x,a) (((x)+(a)-1)/(a))
#define min(a,b) ((a)<(b)?(a):(b))
#define access_ok(p,n) ((p)!=NULL)
#define u64_to_user_ptr(x) ((void *)(uintptr_t)(x))
#define dma_rmb() ((void)0)
#define dma_wmb() ((void)0)
#define cpu_relax() ((void)0)
#define cond_resched() ((void)0)
#define get_task_pid(a,b) ((void*)1)
#define put_pid(x) ((void)0)
#define task_pid(x) ((void*)1)
#define task_tgid(x) ((void*)1)
#define mutex_lock(x) ((void)0)
#define mutex_unlock(x) ((void)0)
#define loff_t int64_t
enum { ACT,OUTPUT,WEIGHT0,NUM_MEM=6 };
struct prj4_mem {void *cpu; size_t bytes; u32 dma;};
struct prj4_residency {
    struct prj4_r_state state;
    struct prj4_mem ext[R_LAYERS][PRJ4_WORKERS];
    bool loaded[PRJ4_R_SLOTS], poisoned;
};
struct prj4_dev {
    struct prj4_residency r;
    struct prj4_mem mem[NUM_MEM];
    void *reader,*owner; u64 weight_copy_total; u32 pending,ready; bool removing;
};
struct file {struct prj4_dev *private_data;};
static unsigned char *user_model,*oracle,act[2176];
static size_t model_size;
static uint64_t weight_bytes, act_bytes, clock_ns, epoch_source;
static bool protected;
static size_t copy_from_user(void *dst,const void *src,size_t n)
{
    uintptr_t p=(uintptr_t)src,u=(uintptr_t)user_model;
    if(p>=u && p-u<model_size){
        assert(!protected && n<=model_size-(p-u));
        weight_bytes+=n;
    } else if(src==act)act_bytes+=n;
    memcpy(dst,src,n);
    return 0;
}
static size_t copy_to_user(void *dst,const void *src,size_t n){memcpy(dst,src,n);return 0;}
static u64 next_epoch(void){return ++epoch_source;}
static u64 ktime_get_ns(void){return ++clock_ns;}
static void usleep_range(unsigned lo,unsigned hi){clock_ns+=lo*1000;}
static void block(struct prj4_mem *m,size_t n,u32 dma)
{
    m->bytes=ALIGN(n,4096UL); m->cpu=calloc(1,m->bytes); m->dma=dma; assert(m->cpu);
}
static int alloc_extent(struct prj4_dev *d,unsigned g,unsigned p,size_t n)
{
    block(&d->r.ext[g][p],n,0x10000000+(4*g+p)*0x200000); return 0;
}
static void free_extent(struct prj4_dev *d,struct prj4_mem *m){free(m->cpu);m->cpu=NULL;}
static int hex2bin(u8 *dst,const char *src,size_t n)
{
    for(size_t i=0;i<n;i++){
        char s[]={src[2*i],src[2*i+1],0},*e;
        dst[i]=(u8)strtoul(s,&e,16); if(*e)return -1;
    }
    return 0;
}
static u32 reg_read(struct prj4_dev *,u32,u32);
static void reg_write(struct prj4_dev *,u32,u32,u32);
#include "command.inc"
#include "copy_weight.inc"
#include "transfer.inc"
#include "resident.inc"
#include "resident_ioctl.inc"

/* Slot data below comes from independently parsed CSV, never catalog.inc. */
struct source {unsigned offset,rows,blocks;};
static struct source slots[126],current;
static unsigned coordinate;
static u32 regs[4][32];
static const u8 *resolve(struct prj4_dev *d,unsigned port,u32 dma,size_t n)
{
    const struct prj4_mem *m=&d->mem[WEIGHT0+port];
    if(m->dma==dma && n<=m->bytes)return m->cpu;
    for(unsigned g=0;g<R_LAYERS;g++){
        m=&d->r.ext[g][port];
        if(m->cpu && dma>=m->dma && (uint64_t)dma+n<=(uint64_t)m->dma+m->bytes)
            return (u8*)m->cpu+(dma-m->dma);
    }
    abort();
}
static u32 reg_read(struct prj4_dev *d,u32 port,u32 reg){return regs[port][reg/4];}
static void reg_write(struct prj4_dev *d,u32 p,u32 reg,u32 value)
{
    u32 *r=regs[p];r[reg/4]=value;
    if(reg!=START)return;
    unsigned rows=r[ROWS/4], first=(r[OUT_BASE/4]-d->mem[OUTPUT].dma)/8;
    unsigned blocks=r[BLOCKS/4],stride=blocks*34,length=rows*stride;
    assert(first==p*(current.rows/4) && rows==current.rows/4 && blocks==current.blocks);
    assert(r[BASE/4]==d->mem[ACT].dma && r[LENGTH/4]==ALIGN(stride,16)+length);
    const u8 *w=resolve(d,p,r[WEIGHT_BASE/4],length),*a=d->mem[ACT].cpu;
    assert(!memcmp(w,oracle+current.offset+first*stride,length));
    assert(!memcmp(act,a,stride));
    int64_t *out=d->mem[OUTPUT].cpu;
    /* Activation has one exact +1.0 coordinate in its first Q8 block. */
    for(unsigned i=0;i<rows;i++,w+=stride){
        unsigned half=w[0]+256*w[1],e=(half>>10)&31;
        int mant=(half&1023)+(e?1024:0);assert(e!=31);
        int dot=0;
        for(unsigned j=0;j<32;j++)dot+=(int8_t)w[j+2]*(int8_t)a[j+2];
        out[first+i]=(int64_t)dot*mant*(half&32768?-1:1)*(INT64_C(1)<<((e?e:1)+15));
    }
    r[STATUS/4]=DONE;r[CYCLES/4]=20+rows;r[BYTES/4]=r[LENGTH/4];
    r[ROWS_DONE/4]=r[EMITTED/4]=rows;r[ACT_BEATS/4]=ALIGN(stride,16)/16;
    r[WEIGHT_BEATS/4]=length/16;r[WRITE_BYTES/4]=rows*8;r[RESPONSES/4]=DIV_ROUND_UP(rows/2,16);
}
static uint64_t run(struct prj4_dev *d,unsigned id,bool resident,unsigned spin)
{
    current=slots[id];
    struct prj4_r_run rr={ .slot=id,.epoch=d->r.state.epoch,.spin_us=spin };
    struct prj4_job *j=&rr.job;
    j->rows=current.rows;j->blocks=current.blocks;j->batch=1;j->activation=(uintptr_t)act;
    unsigned stride=j->blocks*34;
    if(!resident)j->weights=(uintptr_t)(user_model+current.offset);
    uint64_t before=weight_bytes,activations=act_bytes;
    assert((resident?resident_ioctl(d,PRJ4_R_RUN,&rr):submit(d,j))==0);
    assert(weight_bytes-before==(resident?0:(uint64_t)stride*j->rows) && act_bytes-activations==stride);
    assert(j->launched_mask==15 && j->completed_mask==15 && j->valid_mask==15);
    assert(!resident || (rr.state.load_weight_user_bytes==PRJ4_R_BYTES && rr.state.warm_weight_user_bytes==0));
    int64_t output[4096];
    struct file f={d};
    assert(prj4_read(&f,(void*)output,j->rows*8,NULL)==(ssize_t)j->rows*8);
    uint64_t fingerprint=14695981039346656037ULL;
    for(unsigned i=0;i<j->rows;i++){
        const u8 *w=oracle+current.offset+stride*i;
        unsigned bits=w[0]+256*w[1],exp=(bits>>10)&31;
        double half=ldexp(exp?1.0+(bits&1023)/1024.0:(bits&1023)/1024.0,exp?(int)exp-15:-14);
        int64_t expected=(int64_t)ldexp(half*(int8_t)w[2+coordinate]*(bits&32768?-1:1),40);
        assert(output[i]==expected);
        fingerprint=(fingerprint^(uint64_t)output[i])*1099511628211ULL;
    }
    return fingerprint;
}
static struct prj4_r_load descriptor(unsigned i,uint64_t epoch)
{
    struct source s=slots[i];
    return (struct prj4_r_load){.epoch=epoch,.slot=i,.gguf_offset=s.offset,.rows=s.rows,.blocks=s.blocks,.weight=(uintptr_t)(user_model+s.offset)};
}
static void set_token(unsigned x){memset(act,0,sizeof act);act[1]=0x3c;act[2+x]=1;coordinate=x;}
int main(int argc,char **argv)
{
    assert(argc==3);
    FILE *f=fopen(argv[2],"r");assert(f);
    for(unsigned i=0;i<126;i++)assert(fscanf(f,"%u%u%u",&slots[i].offset,&slots[i].rows,&slots[i].blocks)==3);
    fclose(f);
    int fd=open(argv[1],O_RDONLY);struct stat st;
    assert(fd>=0 && fstat(fd,&st)==0);model_size=st.st_size;
    user_model=mmap(NULL,model_size,PROT_READ,MAP_PRIVATE,fd,0);
    oracle=mmap(NULL,model_size,PROT_READ,MAP_PRIVATE,fd,0);close(fd);
    assert(user_model!=MAP_FAILED && oracle!=MAP_FAILED);
    struct prj4_dev d={.owner=(void*)1};
    for(unsigned i=0;i<NUM_MEM;i++)block(&d.mem[i],i==0?2176:i==1?32768:1024*2176,0x400000*(i+1));
    uint64_t hashes[126],actual[126];
    set_token(9);
    for(unsigned rep=0;rep<2;rep++)for(unsigned id=0;id<126;id++)hashes[id]=run(&d,id,false,0);
    uint64_t old_bytes=weight_bytes,old_act=act_bytes;
    assert(old_bytes==2ULL*PRJ4_R_BYTES && old_act==2ULL*119952);
    struct prj4_r_state st1={0},st2={0};
    assert(resident_ioctl(&d,PRJ4_R_BEGIN,&st1)==0);
    assert(resident_ioctl(&d,PRJ4_R_SEAL,&st1)==-ENODATA);
    struct prj4_r_run bad={.epoch=st1.epoch};
    assert(resident_ioctl(&d,PRJ4_R_RUN,&bad)==-EPERM);
    struct prj4_r_load l=descriptor(0,st1.epoch);
    l.weight=(uintptr_t)(user_model+slots[3].offset);
    assert(resident_ioctl(&d,PRJ4_R_LOAD,&l)==-EBADMSG);
    assert(resident_ioctl(&d,PRJ4_R_SEAL,&st1)==-EPERM);
    release_resident(&d);
    assert(resident_ioctl(&d,PRJ4_R_BEGIN,&st2)==0 && st2.epoch!=st1.epoch);
    assert(resident_ioctl(&d,PRJ4_R_LOAD,&l)==-ESTALE);
    uint64_t before=weight_bytes;
    for(unsigned id=0;id<126;id++){
        l=descriptor(id,st2.epoch);
        assert(resident_ioctl(&d,PRJ4_R_LOAD,&l)==0);
        assert(resident_ioctl(&d,PRJ4_R_LOAD,&l)==-EEXIST);
    }
    assert(resident_ioctl(&d,PRJ4_R_SEAL,&st2)==0 && st2.sealed && st2.slots_loaded==126);
    uint64_t uploaded=weight_bytes-before;
    assert(uploaded==PRJ4_R_BYTES && st2.load_weight_user_bytes==uploaded);
    assert(resident_ioctl(&d,PRJ4_R_SEAL,&st2)==-EPERM && resident_ioctl(&d,PRJ4_R_LOAD,&l)==-EPERM);
    before=weight_bytes;uint64_t before_act=act_bytes;
    protected=true;assert(!mprotect(user_model,model_size,PROT_NONE));
    bad.epoch=st2.epoch;bad.job.weights=(uintptr_t)user_model;bad.job.activation=(uintptr_t)act;
    bad.job.rows=slots[0].rows;bad.job.blocks=slots[0].blocks;bad.job.batch=1;
    assert(resident_ioctl(&d,PRJ4_R_RUN,&bad)==-EINVAL);
    bad.job.weights=0;bad.spin_us=251;assert(resident_ioctl(&d,PRJ4_R_RUN,&bad)==-EINVAL);
    bad.spin_us=0;bad.job.rows++;assert(resident_ioctl(&d,PRJ4_R_RUN,&bad)==-EINVAL);
    for(unsigned rep=0;rep<3;rep++){
        set_token(rep==2?18:9);
        for(unsigned i=0;i<126;i++){
            unsigned id=rep==1?125-i:i;
            actual[id]=run(&d,id,true,rep==1?250:0);
            assert((actual[id]==hashes[id])==(rep!=2));
        }
        assert(actual[0]!=actual[3]);
    }
    assert(resident_ioctl(&d,PRJ4_R_STATE,&st2)==0 && st2.resident_runs==378);
    assert(d.weight_copy_total==weight_bytes);
    assert(weight_bytes==before && act_bytes-before_act==3ULL*119952 && st2.warm_weight_user_bytes==0);
    release_resident(&d);assert(resident_ioctl(&d,PRJ4_R_RUN,&bad)==-ESTALE);
    assert(resident_ioctl(&d,PRJ4_R_BEGIN,&st1)==0 && st1.epoch!=st2.epoch);
    assert(resident_ioctl(&d,PRJ4_R_RUN,&bad)==-ESTALE);release_resident(&d);
    for(unsigned i=0;i<NUM_MEM;i++)free(d.mem[i].cpu);
    munmap(user_model,model_size);munmap(oracle,model_size);
    printf("{\"source\":\"production driver includes, memory and MMIO double\",\"legacy_forwards\":2,\"legacy_weight_bytes\":%"PRIu64",\"legacy_activation_bytes\":%"PRIu64",\"sealed_upload_bytes\":%"PRIu64",\"protected_warm_forwards\":3,\"warm_commands\":378,\"warm_weight_bytes\":%"PRIu64",\"warm_activation_bytes\":%"PRIu64",\"same_shape_K_V_distinguished\":true,\"release_and_stale_epoch_rejected\":true}\n",old_bytes,old_act,uploaded,weight_bytes-before,act_bytes-before_act);
}
