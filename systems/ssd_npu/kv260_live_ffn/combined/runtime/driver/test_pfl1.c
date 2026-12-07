/* SPDX-License-Identifier: GPL-2.0-only
 * Exercise the exact launch and selection code against a stand-in register bank.
 * The fake computes no MACs; the board smoke test supplies independent Q40 values.
 */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pfl1.h"
typedef __u32 u32;
typedef __u64 u64;
typedef __s64 s64;
#define __user
#define __iomem
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define DIV_ROUND_UP(n,d) (((n)+(d)-1)/(d))
#define lower_32_bits(n) ((u32)(n))
#define u64_to_user_ptr(n) ((void *)(uintptr_t)(n))
#define access_ok(p,n) ((p)!=NULL && (n)>0)
#define copy_from_user(dst,src,n) (memcpy((dst),(src),(n)),0)
#define copy_to_user(dst,src,n) (memcpy((dst),(src),(n)),0)
#define kvmalloc_array(n,z,g) calloc((n),(z))
#define kvfree(p) free(p)
#define dma_wmb() ((void)0)
enum {START=4,STATUS=8,BASE=12,LENGTH=16,ROWS=20,BATCH=24,CYCLES=28,BYTES=32,
      ROWS_DONE=36,EMITTED=40,FLAGS=44,ACT_BEATS=48,WEIGHT_BEATS=52,RESULTS=0x40000,
      TIMEOUT_US=2000000,BUSY=1,DONE=2,FAULT=4};
struct pfl1_dev { void *regs; struct pfl1_info info; u64 dma; bool pending; };
static u32 regs[0x80000/4];
static u32 read_count,write_count,corrupt,terminal_status;
static bool timeout,failure;
static u64 ktime_get_ns(void) { static u64 n;return ++n; }
static u32 readl(void *p){
    size_t addr=(char *)p-(char *)regs;
    assert(addr<sizeof(regs) && !(addr&3));
    if (addr>=RESULTS) {
        assert(!timeout && !failure);
        ++read_count;
    }
    return regs[addr/4];
}
static void writel(u32 v,void *p) {
    size_t addr=(char *)p-(char *)regs;
    assert(addr<=BATCH && addr!=STATUS && !(addr&3));
    regs[addr/4]=v;
    ++write_count;
    if(addr==START) {
        u32 rows=regs[ROWS/4],batch=regs[BATCH/4];
        assert(v==1);
        regs[STATUS/4]=timeout ? BUSY : terminal_status;
        regs[CYCLES/4]=168;
        regs[BYTES/4]=regs[LENGTH/4];
        regs[ROWS_DONE/4]=rows;
        regs[EMITTED/4]=rows*batch;
        regs[ACT_BEATS/4]=batch*43;
        regs[WEIGHT_BEATS/4]=(rows*680+15)/16;
        regs[FLAGS/4]=failure;
        if (corrupt) regs[corrupt/4]=0;
    }
}
#define readl_poll_timeout(p,s,cond,sl,us) (((s)=readl(p)),(cond) ? 0 : -ETIMEDOUT)
#include "pfl1_command.inc"
_Static_assert(sizeof(struct pfl1_info)==24,"info");
_Static_assert(sizeof(struct pfl1_run)==120,"run");
_Static_assert(sizeof(struct pfl1_stats)==72,"stats");
static const struct pfl1_run original={.rows=3,.batch=8,.row_first=1,.row_count=2,.token_first=2,.token_count=3,.result_capacity=6};
static long run(struct pfl1_dev *d,struct pfl1_run *r){
    return pfl1_submit(d,r,ktime_get_ns());
}
static void bad(struct pfl1_dev *d,struct pfl1_run r){
    u32 w=write_count;
    assert(run(d,&r)==-EINVAL && write_count==w);
}
int main(void) {
    struct pfl1_dev d={.regs=regs,.info.buffer_bytes=64U<<20,.dma=0x30000000ULL};
    struct pfl1_run r=original;
    s64 result[8];
    u32 row,tok,i,portions[]={CYCLES,BYTES,ROWS_DONE,EMITTED,ACT_BEATS,WEIGHT_BEATS};
    for(row=0;row<4096;row++)
        for(tok=0;tok<8;tok++){
            u32 s=RESULTS/4+2*(8*row+tok);
            regs[s]=0xffff0000U|tok;
            regs[s+1]=0x80000000U|row;
        }
    terminal_status=DONE;
    r.result_ptr=(uintptr_t)result;
    r.offset=688;
    assert(run(&d,&r)==0 && !d.pending && read_count==12);
    assert(regs[BASE/4]==d.dma+688 && regs[LENGTH/4]==7552);
    assert(r.stats.result_bytes==48 && r.stats.result_words==12 && r.stats.command_ns>0 &&
           r.stats.readback_ns>0 && r.stats.kernel_ns>=r.stats.command_ns+r.stats.readback_ns);
    for(i=0;i<6;i++)
        assert((u64)result[i]==(((u64)(0x80000001U+i/3)<<32) | (0xffff0002U+i%3)));
    r=(struct pfl1_run){.rows=4096,.batch=8,.row_first=4095,.row_count=1,.token_first=7,.token_count=1,.result_ptr=(uintptr_t)result,.result_capacity=1};
    assert(run(&d,&r)==0 && (u64)result[0]==0x80000fffffff0007ULL);
    r=(struct pfl1_run){.rows=1,.batch=1};
    assert(run(&d,&r)==0 && !r.stats.result_words && regs[LENGTH/4]==1376);
    r.rows=0; bad(&d,r);
    r.rows=4097; bad(&d,r);
    r.rows=1;r.batch=9;bad(&d,r);
    r.batch=0;bad(&d,r);
    r.batch=1;r.offset=1;bad(&d,r);
    r.offset=0xfffffff0U;bad(&d,r);
    r.offset=d.info.buffer_bytes-16;bad(&d,r);
    r=original;r.result_ptr=(uintptr_t)result;r.token_first=7;bad(&d,r);
    r=original;r.result_ptr=(uintptr_t)result;r.row_first=0xffffffffU;bad(&d,r);
    r=original;r.result_ptr=0;bad(&d,r);
    r=original;r.result_ptr=(uintptr_t)result;r.result_capacity=5;bad(&d,r);
    r=original;r.result_ptr=(uintptr_t)result;r.reserved=1;bad(&d,r);
    r=original;r.result_ptr=(uintptr_t)result;r.row_count=0;bad(&d,r);
    r=original;r.result_ptr=(uintptr_t)result;
    for(i=0;i<sizeof(portions)/sizeof(portions[0]);i++){
        corrupt=portions[i];u32 n=read_count;
        assert(run(&d,&r)==-EIO && n==read_count && r.stats.result_words==0 && !d.pending);
    }
    corrupt=0;failure=true;
    assert(run(&d,&r)==-ERANGE && !r.stats.result_words && !d.pending);
    terminal_status=DONE|FAULT;
    assert(run(&d,&r)==-ERANGE && !r.stats.result_words && !d.pending);
    corrupt=BYTES;
    assert(run(&d,&r)==-EIO && !r.stats.result_words && !d.pending);
    corrupt=0;failure=false;
    assert(run(&d,&r)==-EIO && !r.stats.result_words && !d.pending);
    terminal_status=FAULT;
    assert(run(&d,&r)==-EIO && !r.stats.result_bytes && !d.pending);
    timeout=true;
    assert(run(&d,&r)==-ETIMEDOUT && d.pending && !r.stats.result_bytes);
    assert(run(&d,&r)==-EBUSY && d.pending);
    regs[STATUS/4]=0;assert(run(&d,&r)==-EBUSY && d.pending);
    regs[STATUS/4]=FAULT;timeout=false;terminal_status=DONE;
    assert(run(&d,&r)==0 && !d.pending);
    puts("PASS PFL1 ABI, odd/even bounds, fixed-stride signed PIO, count-only, fault, timeout, retirement");
    return 0;
}
