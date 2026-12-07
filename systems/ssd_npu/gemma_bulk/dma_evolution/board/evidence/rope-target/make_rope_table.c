#include "rope_table.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

// Binary output [local/global][position][128 pairs][cos, sin], LE binary32.
int main(int argc,char **argv) {
    char *end;
    if(argc!=3) { fprintf(stderr,"usage: make_rope_table CONTEXT OUTPUT\n"); return 1; }
    long context=strtol(argv[1],&end,10);
    if(*end || context<1 || context>32768) return 1;
    uint32_t little=1;
    if(*(char*)&little!=1 || sizeof(float)!=4) return 1;
    FILE *f=fopen(argv[2],"wb");
    if(!f) return 1;
    for(int type=0;type<2;type++) for(int pos=0;pos<context;pos++) {
        float c[128],s[128],pairs[256];
        gemma_rope_coeff(c,s,pos,type==0 ? 10000.f : 1000000.f,1.f);
        for(int i=0;i<128;i++) { pairs[2*i]=c[i]; pairs[2*i+1]=s[i]; }
        if(fwrite(pairs,sizeof(float),256,f)!=256) return 1;
    }
    return fclose(f)!=0;
}
