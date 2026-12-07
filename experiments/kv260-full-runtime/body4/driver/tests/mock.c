// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include "../prj4.h"

typedef uint32_t u32;
typedef uint64_t u64;
typedef int64_t offset_type;
#define loff_t offset_type
#define __user
#define BIT(x) (1U << (x))
#define ALIGN(x,a) (((x)+(a)-1)&~((a)-1))
#define DIV_ROUND_UP(x,a) (((x)+(a)-1)/(a))
#define min(a,b) ((a)<(b)?(a):(b))
#define PRJ4_DEADLINE_NS 1000
#define u64_to_user_ptr(x) ((void *)(uintptr_t)(x))
#define access_ok(p,n) ((p)!=NULL)
#define dma_rmb() ((void)0)
#define dma_wmb() ((void)0)
#define mutex_lock(x) ((void)0)
#define mutex_unlock(x) ((void)0)
enum { ACT, OUTPUT, WEIGHT0, NUM_MEM=6 };
struct mem { void *cpu; u32 dma; };
struct prj4_dev {
    struct mem mem[NUM_MEM]; u32 ready,pending; bool removing;
    int *reader,*owner;
};
struct file { struct prj4_dev *private_data; };
static int pid1, pid2, tgid, *active=&pid1;
#define get_task_pid(a,b) active
#define task_pid(a) active
#define task_tgid(a) (&tgid)
#define put_pid(x) ((void)0)
static u64 clock_ns;
static u64 ktime_get_ns(void) { return ++clock_ns; }
static void usleep_range(unsigned lo,unsigned hi) { clock_ns+=100; }
static void *bad_copy_from, *bad_copy_to;
static size_t copy_from_user(void *d,const void *s,size_t n)
{
    if(s==bad_copy_from)return n;
    memcpy(d,s,n);return 0;
}
static size_t copy_to_user(void *d,const void *s,size_t n)
{
    if(d==bad_copy_to)return n;
    memcpy(d,s,n);return 0;
}
static u32 reg_read(struct prj4_dev *,u32,u32);
static void reg_write(struct prj4_dev *,u32,u32,u32);
#include "../command.inc"
#include "../transfer.inc"

static u32 regs[4][32], starts, expect, wait_count[4];
static int hang=-1, fault=-1, busted=-1;
static int fault_reg;
static uint8_t *weight,act[2176];
static int64_t outputs[4096];
static u32 model_rows,model_blocks;
static unsigned submits;
static const int64_t bias=INT64_C(0x3cedab13700);

static void reg_write(struct prj4_dev *d,u32 p,u32 reg,u32 value)
{
    u32 *r=regs[p];
    r[reg/4]=value;
    if(reg!=START)return;
    assert(value==3 && !(starts&BIT(p)));
    for(unsigned q=0;q<4;q++)
        if(expect&BIT(q)) assert(regs[q][BLOCKS/4]==model_blocks);
    starts|=BIT(p);
    unsigned n=r[ROWS/4], stride=model_blocks*34;
    unsigned first=(r[OUT_BASE/4]-d->mem[OUTPUT].dma)/8;
    assert(r[BATCH/4]==1 && r[MODE/4]==1 && n>0 && n<=1024);
    assert(r[BASE/4]==d->mem[ACT].dma);
    assert(r[WEIGHT_BASE/4]==d->mem[WEIGHT0+p].dma);
    assert(first+n<=model_rows && !(first%2));
    assert(r[OUT_LEN/4]==8*n && r[LENGTH/4]==ALIGN(stride,16)+ALIGN(stride*n,16));
    uint8_t *a=d->mem[ACT].cpu,*w=d->mem[WEIGHT0+p].cpu;
    assert(!memcmp(a,act,stride) && !memcmp(w,weight+first*stride,n*stride));
    for(unsigned k=stride;k<ALIGN(stride,16);k++)assert(a[k]==0);
    for(unsigned k=n*stride;k<ALIGN(n*stride,16);k++)assert(w[k]==0);
    for(unsigned i=0;i<n;i++) {
        int64_t result=bias*(first+i)-a[(first+i)%stride]-w[i*stride];
        memcpy((uint8_t *)d->mem[OUTPUT].cpu+(first+i)*8,&result,8);
    }
    r[STATUS/4]=BUSY;r[CYCLES/4]=21+n;
    r[BYTES/4]=r[LENGTH/4];r[ROWS_DONE/4]=r[EMITTED/4]=n;
    r[ACT_BEATS/4]=ALIGN(stride,16)/16;r[WEIGHT_BEATS/4]=ALIGN(n*stride,16)/16;
    r[WRITE_BYTES/4]=8*n;r[RESPONSES/4]=DIV_ROUND_UP(DIV_ROUND_UP(n,2),16);
    if((int)p==busted)r[fault_reg/4]=r[fault_reg/4] ? 0 : 1;
}
static u32 reg_read(struct prj4_dev *d,u32 p,u32 reg)
{
    u32 *r=regs[p];
    if(starts) assert(starts==expect); /* No waits/snapshots between doorbells. */
    if(reg==STATUS && r[STATUS/4]==BUSY && (int)p!=hang && ++wait_count[p]>=p+1)
        r[STATUS/4]=((int)p==fault) ? FAULT : DONE;
    return r[reg/4];
}

static struct prj4_job job(struct prj4_dev *d,u32 n,u32 b)
{
    struct prj4_job j={.rows=n,.blocks=b,.batch=1,
        .weights=(uintptr_t)weight,.activation=(uintptr_t)act};
    assert(!d->pending && !d->ready);
    starts=0;expect=(1u<<min(4u,(n+1)/2))-1;
    model_rows=n;model_blocks=b;
    memset(regs,0,sizeof(regs));memset(wait_count,0,sizeof(wait_count));
    memset(d->mem[OUTPUT].cpu,0x5a,4096*8);
    hang=fault=busted=-1; bad_copy_from=bad_copy_to=NULL;
    return j;
}
static void run_ok(struct prj4_dev *d,unsigned n,unsigned b)
{
    struct prj4_job j=job(d,n,b);
    struct file f={.private_data=d};
    assert(submit(d,&j)==0 && d->pending==0);
    assert(j.launched_mask==expect && j.completed_mask==expect && j.valid_mask==expect);
    assert(submit(d,&j)==-EBUSY);
    active=&pid2; assert(prj4_read(&f,(void *)outputs,8*n,NULL)==-EPERM);active=&pid1;
    assert(prj4_read(&f,(void *)outputs,8*n,NULL)==8*n);
    assert(prj4_read(&f,(void *)outputs,8*n,NULL)==-ENODATA);
    for(unsigned r=0;r<n;r++)
        assert(outputs[r]==bias*r-act[r%(34*b)]-weight[r*34*b]);
    if(n<4096)assert(((uint8_t*)d->mem[OUTPUT].cpu)[8*n]==0x5a);
    submits++;
}
int main(void)
{
    struct prj4_dev d={.owner=&tgid};
    struct file f={.private_data=&d};
    const size_t shapes[]={1,2,3,4,5,6,7,8,9,63,127,129,257,639,640,1023,1024,1536,2048,4093,4095,4096};
    const unsigned widths[]={20,32,64};
    weight=malloc(4096*2176);
    for(unsigned i=0;i<4096*2176;i++)weight[i]=(i*29+(i>>9))&255;
    for(unsigned i=0;i<sizeof(act);i++)act[i]=(i*17)&255;
    for(unsigned i=0;i<NUM_MEM;i++) {
        d.mem[i].dma=(i+1)*0x400000;
        d.mem[i].cpu=malloc(i==ACT?sizeof(act):i==OUTPUT?4096*8:1024*2176);
        assert(d.mem[i].cpu);
    }
    for(unsigned n=1;n<=4096;n++) {
        struct prj4_job j={.rows=n};
        partition(&j);
        unsigned offset=0;
        for(unsigned p=0;p<4;p++){
            struct prj4_child *c=&j.child[p];
            if(!c->count)continue;
            assert(c->first==offset && !(offset%2) && c->count<=1024);
            offset+=c->count;
        }
        assert(offset==n);
    }
    for(unsigned i=0;i<sizeof(shapes)/sizeof(*shapes);i++)
        for(unsigned k=0;k<3;k++)run_ok(&d,shapes[i],widths[k]);
    struct prj4_job j=job(&d,640,20);
    j.rows=0;assert(submit(&d,&j)==-EINVAL);
    j.rows=4097;assert(submit(&d,&j)==-EINVAL);
    j.rows=640;j.blocks=31;assert(submit(&d,&j)==-EINVAL);
    j.blocks=20;j.batch=2;assert(submit(&d,&j)==-EINVAL);
    j.batch=1;j.reserved=1;assert(submit(&d,&j)==-EINVAL);
    j.reserved=0;bad_copy_from=weight+160*680;assert(submit(&d,&j)==-EFAULT && !starts);
    j=job(&d,640,20);bad_copy_to=&j;assert(submit(&d,&j)==-EFAULT && !d.ready);
    int ct[]={CYCLES,BYTES,ROWS_DONE,EMITTED,FLAGS,ACT_BEATS,WEIGHT_BEATS,WRITE_BYTES,RESPONSES,WRITE_FAULT};
    for(unsigned p=0;p<4;p++)for(unsigned c=0;c<sizeof(ct)/sizeof(*ct);c++) {
        j=job(&d,257,20);busted=p;fault_reg=ct[c];
        assert(submit(&d,&j)==-EIO && j.launched_mask==15 && j.completed_mask==15);
        assert(j.valid_mask==(15u^BIT(p)) && !d.ready && !d.pending);
    }
    for(unsigned p=0;p<4;p++) {
        j=job(&d,257,20);fault=p;
        assert(submit(&d,&j)==-EIO && j.completed_mask==15 && !d.pending && !d.ready);
        j=job(&d,257,20);hang=p;fault=(p+1)%4;
        assert(submit(&d,&j)==-ETIMEDOUT && j.launched_mask==15 && d.pending==BIT(p));
        assert(j.completed_mask==(15u^BIT(p)) && !d.ready);
        assert(submit(&d,&j)==-EBUSY && prj4_read(&f,(void *)outputs,257*8,NULL)==-ENODATA);
        struct prj4_quiet q;
        regs[p][STATUS/4]=0;inspect(&d,&q);assert(q.pending_mask==BIT(p)&&!q.quiescent);
        regs[p][STATUS/4]=DONE;inspect(&d,&q);assert(!q.pending_mask&&q.quiescent);
    }
    j=job(&d,257,32);assert(submit(&d,&j)==0);
    assert(prj4_read(&f,(void *)outputs,16,NULL)==-EMSGSIZE && !d.ready);
    j=job(&d,257,32);assert(submit(&d,&j)==0);bad_copy_to=outputs;
    assert(prj4_read(&f,(void *)outputs,257*8,NULL)==-EFAULT && !d.ready);
    for(unsigned i=0;i<NUM_MEM;i++)free(d.mem[i].cpu);
    free(weight);
    printf("PASS 4096 partitions, %u successful full transfers, 40 counter failures, 4 terminal faults, 4 timeout+fault/drain cases, ownership and user-copy failures\n",submits);
}
