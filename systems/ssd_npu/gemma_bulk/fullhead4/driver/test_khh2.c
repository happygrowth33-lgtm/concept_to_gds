/* SPDX-License-Identifier: GPL-2.0-only
 * Offline CSR/result test for the same mode-4 code compiled in the module.
 * Build on Linux with cc -std=gnu11 -Wall -Wextra -Werror test_khh2.c -o test_khh2
 */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "khh2.h"

typedef __u32 u32;
typedef __u64 u64;
typedef __s64 s64;
#define __iomem
#define __user
#define min(a,b) ((a)<(b) ? (a):(b))
#define lower_32_bits(x) ((u32)(x))
#define copy_from_user(dst,src,len) (memcpy((dst),(src),(len)), 0)
#define copy_to_user(dst,src,len) (memcpy((dst),(src),(len)), 0)

enum { MODE = 0x08, CYCLES = 0x1c, FAULT = 4 };
struct khb_dev { void *regs; u32 size; u64 dma; };
static unsigned writes, submits;
static int begin_error, wait_error;
static u32 status;
static u64 ktime_get_ns(void) { static u64 n; return ++n; }
static u32 readl(void *p) { u32 word; memcpy(&word,p,4); return word; }
static void writel(u32 n,void *p) { writes++; memcpy(p,&n,4); }
static bool valid_range(struct khb_dev *d,u32 off,u32 len)
{
    return len && !((off|len)&15) && off <= d->size && len <= d->size-off;
}
static int khb_begin(struct khb_dev *d) { (void)d; return begin_error; }
static int khb_start_wait(struct khb_dev *d,u32 *s)
{
    (void)d;
    submits++;
    *s = status;
    return wait_error;
}

#include "khh2_head.inc"

_Static_assert(sizeof(struct khh2_lane)==72,"lane ABI");
_Static_assert(sizeof(struct khh2_head)==360,"command ABI");

static void setup(u32 *regs,struct khh2_head *h,u32 rows)
{
    u32 p,j,len=688+680*rows,count=min(rows,4U);
    memset(regs,0,4096);
    memset(h,0,sizeof(*h));
    begin_error=wait_error=0;
    status=2;
    regs[CYCLES/4]=91;
    h->rows=rows;
    for(p=0;p<4;p++){
        u32 *b=regs+(0x100+p*0x80)/4;
        h->offset[p]=len*((p+1)%4);
        regs[(0x60+p*8)/4]=len;
        regs[(0x64+p*8)/4]=0x11111111U*p;
        b[0]=((1U<<count)-1)<<8;
        b[1]=rows; b[2]=len/16;
        b[3]=0xffffff00U+p; b[4]=0xa0000000U+p;
        for(j=0;j<count;j++){
            s64 score=j<2 ? (3LL<<40) : -((s64)j<<40);
            b[8+j*3]=p*rows+j;
            b[9+j*3]=(u32)score;
            b[10+j*3]=(u32)((u64)score>>32);
        }
    }
}

static void rejected(struct khb_dev *d,struct khh2_head *h)
{
    unsigned old_writes=writes,old_submits=submits;
    assert(khh2_head(d,h)==-EINVAL);
    assert(writes==old_writes && submits==old_submits);
}

int main(void)
{
    u32 regs[1024],p,q,r;
    struct khh2_head h;
    struct khb_dev d={.regs=regs,.size=176U<<20,.dma=0x20000000U};
    const u32 sizes[]={2,4,65536};

    for(r=0;r<3;r++){
        u32 rows=sizes[r],len=688+680*rows;
        setup(regs,&h,rows);
        assert(khh2_head(&d,&h)==0 && h.cycles==91 && h.wall_ns>0);
        assert(regs[MODE/4]==4 && regs[0x38/4]==rows);
        for(p=0;p<4;p++){
            assert(regs[(0x40+p*8)/4]==d.dma+h.offset[p]);
            assert(regs[(0x44+p*8)/4]==len);
            assert(h.bytes[p]==len && h.byte_xor[p]==0x11111111U*p);
            assert(h.lane[p].beats==len/16 && h.lane[p].rows==rows);
            assert(h.lane[p].id[0]==p*rows && h.lane[p].score[0]==3LL<<40);
            if(rows>=4) assert(h.lane[p].score[3]==-(3LL<<40));
            assert(h.lane[p].checksum==((u64)(0xa0000000U+p)<<32 | (0xffffff00U+p)));
        }
    }

    for(p=0;p<4;p++){
        setup(regs,&h,4); h.offset[p]++; rejected(&d,&h);
        setup(regs,&h,4); h.offset[p]=0xfffffff0U; rejected(&d,&h);
        setup(regs,&h,4); h.offset[p]=d.size-16; rejected(&d,&h);
        for(q=0;q<p;q++){
            setup(regs,&h,4); h.offset[p]=h.offset[q]+16; rejected(&d,&h);
        }
    }
    setup(regs,&h,4); h.rows=0; rejected(&d,&h);
    h.rows=1; rejected(&d,&h); h.rows=3; rejected(&d,&h);
    h.rows=65538; rejected(&d,&h); h.rows=0xffffffffU; rejected(&d,&h);
    h.rows=4; h.reserved=1; rejected(&d,&h);

    for(p=0;p<4;p++){
        u32 *b=regs+(0x100+p*0x80)/4;
        setup(regs,&h,4); regs[(0x60+p*8)/4]--; assert(khh2_head(&d,&h)==-EIO && h.lane[0].valid_mask==0);
        setup(regs,&h,4); b[0]|=1; assert(khh2_head(&d,&h)==-ERANGE && h.lane[p].flags==1);
        setup(regs,&h,4); b[0]|=2; assert(khh2_head(&d,&h)==-ERANGE && h.lane[p].flags==2);
        setup(regs,&h,4); b[0]=0x300; assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[0]|=0x10; assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[1]--; assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[2]--; assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[8]=4*(p+1); assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[8]++; b[11]--; assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[14]=b[8]; assert(khh2_head(&d,&h)==-EIO);
        setup(regs,&h,4); b[10]=0; assert(khh2_head(&d,&h)==-EIO);
    }

    setup(regs,&h,4); begin_error=-EBUSY; writes=0;
    assert(khh2_head(&d,&h)==-EBUSY && writes==0);
    setup(regs,&h,4); wait_error=-ETIMEDOUT; status=1;
    memset(h.lane,0xff,sizeof(h.lane));
    assert(khh2_head(&d,&h)==-ETIMEDOUT && h.status==1 && !h.lane[3].valid_mask && !h.bytes[0]);
    setup(regs,&h,4); status=2|FAULT; assert(khh2_head(&d,&h)==-EIO && !h.lane[3].valid_mask);
    setup(regs,&h,4); regs[CYCLES/4]=0; assert(khh2_head(&d,&h)==-EIO);
    puts("PASS KHH2 ABI, four-port programming, address bounds, result validation and timeout semantics");
    return 0;
}
