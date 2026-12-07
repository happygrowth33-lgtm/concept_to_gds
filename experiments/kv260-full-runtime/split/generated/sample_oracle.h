/* Independent reference. Finite binary16 scales are exact binary64 values,
 * as is a product of a <=20-bit integer dot and two <=11-bit significands. */
#ifndef FC_SAMPLE_ORACLE_H
#define FC_SAMPLE_ORACLE_H
#include <math.h>
#include <stdint.h>
static double fc_half_double(const uint8_t *p){
    unsigned h=p[0]|((unsigned)p[1]<<8), exp=(h>>10)&31, fraction=h&1023;
    if(exp==31)return NAN;
    double val=exp?ldexp((double)(1024+fraction),(int)exp-25):ldexp((double)fraction,-24);
    return (h&32768)?-val:val;
}
static int fc_sample_oracle(const uint8_t *w,const uint8_t *x,unsigned blocks,int64_t got){
    __int128 acc=0;
    for(unsigned j=0;j<blocks;j++,w+=34,x+=34){
        int dot=0;
        for(unsigned k=2;k<34;k++)dot+=(int)(int8_t)w[k]*(int)(int8_t)x[k];
        double value=floor(ldexp((double)dot*fc_half_double(w)*fc_half_double(x),40));
        if(!isfinite(value) || value < -0x1p63 || value >= 0x1p63)return 0;
        acc+=(int64_t)value;
    }
    return acc==got;
}
#endif
