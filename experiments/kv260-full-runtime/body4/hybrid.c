/* Routes one already-pinned synchronous GGML projection command by actual B.
 * The next FC_DMA record from the graph binds the route to its tensor name. */
#define _POSIX_C_SOURCE 200809L
#include "../projection_iface.h"
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
typedef int (*four_fn)(const char*,const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
static fc_submit_fn scalar;
static four_fn four;
static unsigned seq;
int fc_submit_projection(const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
static int setup(void){
    const char *s=getenv("FC_SCALAR_DSO"),*f=getenv("FC_FOUR_DSO");
    if(!s || !f || s[0]!='/' || f[0]!='/'){errno=EINVAL;return -1;}
    void *a=dlopen(s,RTLD_NOW|RTLD_LOCAL),*b=dlopen(f,RTLD_NOW|RTLD_LOCAL);
    if(!a || !b){errno=ENOENT;return -1;}
    fc_submit_fn ss=(fc_submit_fn)dlsym(a,"fc_submit_projection");
    four_fn ff=(four_fn)dlsym(b,"fc_submit_body4");
    if(!ss || !ff || ss==fc_submit_projection){errno=ENOSYS;return -1;}
    four=ff;scalar=ss;return 0;
}
int fc_submit_projection(const uint8_t *weight,const uint8_t *act,unsigned L,unsigned R,unsigned B,int64_t *out,struct fc_stats *s){
    if((!scalar || !four) && setup())return -1;
    if(!B || B>8){errno=EINVAL;return -1;}
    int rc=B==1?four("join_next_FC_DMA",weight,act,L,R,B,out,s):scalar(weight,act,L,R,B,out,s);
    if(rc<0)return rc;
    fprintf(stderr,"FC_ROUTE seq=%u route=%s batch=%u blocks=%u rows=%u cycles=%u output_bytes=%u\n",
        ++seq,B==1?"four_b1":"fifth_b8",B,L,R,s->cycles,s->out_bytes);
    return 0;
}
