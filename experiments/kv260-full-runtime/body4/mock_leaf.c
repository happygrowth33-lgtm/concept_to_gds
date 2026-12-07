/* Portable arithmetic test provider only; excluded from physical archives. */
#include "../projection_iface.h"
#include "../fixed_model.h"
#include <math.h>
#include <stdlib.h>
static int calculate(const uint8_t*w,const uint8_t*x,unsigned l,unsigned r,unsigned b,int64_t*out,struct fc_stats*s){
    for(unsigned row=0;row<r;row++)for(unsigned t=0;t<b;t++)if(fc_q40(w+row*l*34,x+t*l*34,l,out+row*b+t))return -1;
    if(getenv("FC_MOCK_CORRUPT"))out[0]^=1;
    *s=(struct fc_stats){.cycles=1,.in_bytes=b*((l*34+15)&~15u)+((l*34*r+15)&~15u),.out_bytes=8*r*b,.b_responses=(8*r*b+255)/256};
    return 0;
}
int fc_submit_projection(const uint8_t*w,const uint8_t*x,unsigned l,unsigned r,unsigned b,int64_t*out,struct fc_stats*s){return calculate(w,x,l,r,b,out,s);}
int fc_submit_body4(const char*n,const uint8_t*w,const uint8_t*x,unsigned l,unsigned r,unsigned b,int64_t*out,struct fc_stats*s){(void)n;return b==1?calculate(w,x,l,r,b,out,s):-1;}
