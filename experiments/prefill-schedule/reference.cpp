// Independent scalar Q8_0 dot product in the A53 reduction order. Uses memcpy for unaligned halves.
#include <cstdint>
#include <cstring>
#include "attention_exact.h"
#include "expf_model.h"
static uint16_t halfbits(const uint8_t* p){uint16_t h;std::memcpy(&h,p,2);return h;}
extern "C" int projection(const uint8_t* weights,const uint8_t* act,const uint8_t* gold,int k,int rows){
    int mismatch=0;
    for(int r=0;r<rows;r++){
        float acc[2][4]={};
        const auto* w=weights+r*(k/32)*34;
        for(int b=0;b<k/32;b++){
            const auto* wb=w+b*34;const auto* xb=act+b*34;
            float scale=gqa_h2f(halfbits(wb))*gqa_h2f(halfbits(xb));
            const auto* wi=reinterpret_cast<const int8_t*>(wb+2);
            const auto* xi=reinterpret_cast<const int8_t*>(xb+2);
            for(int l=0;l<4;l++){
                int dot=0;
                for(int j=2*l;j<32;j+=8)dot+=int(wi[j])*xi[j]+int(wi[j+1])*xi[j+1];
                acc[b&1][l]+=float(dot)*scale;
            }
        }
        float a=(acc[0][0]+acc[0][1])+(acc[0][2]+acc[0][3]);
        float b=(acc[1][0]+acc[1][1])+(acc[1][2]+acc[1][3]);
        const float y=a+b;
        mismatch+=std::memcmp(&y,gold+4*r,4)!=0;
    }
    return mismatch;
}
static float exp_arm(float f){return expf_model(f,0);}
extern "C" void flash(const float* q,const uint16_t* k,const uint16_t* v,int n,float* out){
    gqa_fused_denominator=1;
    for(int h=0;h<4;h++)gqa_head(q+h*256,k,v,n,256,1.0f,exp_arm,out+h*256);
}
extern "C" int bridge(const float* g,const float* u,const uint8_t* table,const uint8_t* expected){
    int mismatch=0;
    for(int block=0;block<64;block++){
        float t[32],peak=0;
        for(int i=0;i<32;i++){
            int j=block*32+i;
            float z=g[j]>=10 ? g[j] : gqa_h2f(halfbits(table+2*gqa_f2h(g[j])));
            t[i]=g[j]<=-10 ? 0.0f : z*u[j];
            peak=fmaxf(peak,fabsf(t[i]));
        }
        float d=peak/127.0f;
        float inv=d==0?0:1.0f/d;
        mismatch+=gqa_f2h(d)!=halfbits(expected+34*block);
        for(int i=0;i<32;i++)
            mismatch+=int8_t(lrintf(t[i]*inv))!=int8_t(expected[34*block+2+i]);
    }
    return mismatch;
}
