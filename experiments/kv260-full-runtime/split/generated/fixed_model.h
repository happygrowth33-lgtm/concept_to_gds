#ifndef FC_MODEL_H
#define FC_MODEL_H
#include <stdint.h>
#include <string.h>
static int fc_q40(const uint8_t *w,const uint8_t *x,unsigned blocks,int64_t *answer){
    __int128 sum=0;
    for(unsigned j=0;j<blocks;j++,w+=34,x+=34){
        uint16_t a,b; memcpy(&a,w,2);memcpy(&b,x,2);
        unsigned ea=(a>>10)&31,eb=(b>>10)&31;
        if(ea==31||eb==31)return -1;
        int dot=0;for(int z=2;z<34;z++)dot+=(int)(int8_t)w[z]*(int)(int8_t)x[z];
        int64_t mw=(a&1023)+(ea?1024:0),mx=(b&1023)+(eb?1024:0);
        __int128 term=(__int128)dot*mw*mx;
        if((a^b)&32768)term=-term;
        int shift=(int)(ea?ea:1)+(int)(eb?eb:1)-10;
        if(shift>=0)term*=((__int128)1)<<shift;
        else {
            __int128 divisor=((__int128)1)<<-shift;
            term=term>=0?term/divisor:-((-term+divisor-1)/divisor);
        }
        sum+=term;
    }
    if(sum>INT64_MAX||sum<INT64_MIN)return -1;
    *answer=(int64_t)sum;return 0;
}
#endif
