/* SPDX-License-Identifier: GPL-2.0-only
 * Compile on Linux: cc -Wall -Wextra -Werror -I../../driver test_khh.c -o test_khh
 * Run the driver's real KHH ioctl implementation against a deterministic CSR image.
 */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "khb.h"
#include "khh.h"

typedef __u32 u32;
typedef __u64 u64;
typedef __s64 s64;
#define __iomem
#define __user
#define min(a,b) ((a)<(b) ? (a):(b))
#define copy_from_user(dst,src,len) (memcpy((dst),(src),(len)), 0)
#define copy_to_user(dst,src,len) (memcpy((dst),(src),(len)), 0)
static u64 ktime_get_ns(void) { static u64 n; return ++n; }
static u32 readl(void *p) { u32 word; memcpy(&word,p,4); return word; }
struct khb_dev { void *regs; u32 size; };
static int valid_range(struct khb_dev *d,u32 off,u32 len)
{
    return len && !((off|len)&15) && off<=d->size && len<=d->size-off;
}
static int cmd_err, submitted;
static struct khb_run submitted_run;
static int khb_command(struct khb_dev *d,struct khb_run *x)
{
    (void)d;
    submitted++;
    submitted_run=*x;
    x->status=2;
    x->cycles=37;
    x->bytes[0]=x->length[0]; x->bytes[1]=x->length[1];
    return cmd_err;
}

#include "khh_head.inc"

_Static_assert(sizeof(struct khh_lane)==72,"lane ABI");
_Static_assert(sizeof(struct khh_head)==192,"command ABI");

static void result_bank(u32 *regs,u32 port,u32 rows)
{
    u32 *bank=regs+(0x100+0x80*port)/4;
    u32 count=min(rows,4U),j;
    bank[0]=((1U<<count)-1)<<8;
    bank[1]=rows; bank[2]=(688+680*rows)/16;
    bank[3]=0xffffffffU; bank[4]=0xf0000000U;
    for(j=0;j<count;j++){
        s64 score= j<2 ? 7 : -(s64)j;
        bank[8+j*3]=port*rows+j;
        bank[9+j*3]=(u32)score;
        bank[10+j*3]=(u32)((u64)score>>32);
    }
}

int main(void)
{
    u32 regs[1024]={0};
    struct khb_dev d={.regs=regs,.size=176U<<20};
    const u32 sizes[]={2,4,KHH_MAX_ROWS_PER_PORT};
    size_t i;
    for(i=0;i<sizeof(sizes)/sizeof(sizes[0]);i++){
        u32 rows=sizes[i],len=688+680*rows;
        struct khh_head h={.rows=rows,.offset={0,len}};
        result_bank(regs,0,rows); result_bank(regs,1,rows);
        assert(khh_head(&d,&h)==0 && h.bytes[0]==len && h.bytes[1]==len);
        assert(submitted_run.mode==3 && submitted_run.offset[1]==len);
        assert(h.lane[1].id[0]==rows && h.lane[1].score[0]==7);
        assert(h.lane[0].checksum==0xf0000000ffffffffULL);
        if(rows>=4) assert(h.lane[0].score[3]==-3);
    }
    {
        u32 rows=4,len=688+680*rows, *b=regs+0x100/4;
        struct khh_head h={.rows=rows,.offset={0,len}};
        int old=submitted;
        h.offset[1]=len-16; assert(khh_head(&d,&h)==-EINVAL);
        h.offset[1]=0xfffffff0U; assert(khh_head(&d,&h)==-EINVAL);
        h.offset[1]=len; h.rows=3; assert(khh_head(&d,&h)==-EINVAL);
        h.rows=0x80000000U; assert(khh_head(&d,&h)==-EINVAL);
        h.rows=rows; assert(submitted==old);
        result_bank(regs,0,rows); result_bank(regs,1,rows);
        b[0]|=1; assert(khh_head(&d,&h)==-ERANGE && h.lane[0].flags==1);
        b[0]=0x300; assert(khh_head(&d,&h)==-EIO);
        result_bank(regs,0,rows); b[1]--; assert(khh_head(&d,&h)==-EIO);
        result_bank(regs,0,rows); b[2]++; assert(khh_head(&d,&h)==-EIO);
        result_bank(regs,0,rows); b[8]=rows; assert(khh_head(&d,&h)==-EIO);
        result_bank(regs,0,rows); b[8]=1; b[11]=0; assert(khh_head(&d,&h)==-EIO);
        result_bank(regs,0,rows); b[14]=b[8]; assert(khh_head(&d,&h)==-EIO);
        result_bank(regs,0,rows); b[9]=1; assert(khh_head(&d,&h)==-EIO);
        cmd_err=-ETIMEDOUT;
        memset(&h.lane,0xff,sizeof(h.lane));
        assert(khh_head(&d,&h)==-ETIMEDOUT && !h.lane[0].valid_mask && !h.lane[1].checksum);
    }
    puts("PASS KHH_HEAD ABI, allocation bounds, global rank IDs, signed scores, flags and timeouts");
    return 0;
}
