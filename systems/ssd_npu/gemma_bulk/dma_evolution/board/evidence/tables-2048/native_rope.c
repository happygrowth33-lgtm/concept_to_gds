// Native CPU GGML graph oracle. No formula for cosine or sine appears here.
#include "ggml.h"
#include "ggml-cpu.h"
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { NPOS=2048, WIDTH=256, PAIRS=128 };
static int check_kind(const char *file,const char *name,float base) {
    struct ggml_init_params params={.mem_size=16u<<20,.mem_buffer=NULL,.no_alloc=false};
    struct ggml_context *ctx=ggml_init(params);
    if(!ctx)return 2;
    struct ggml_tensor *x=ggml_new_tensor_3d(ctx,GGML_TYPE_F32,WIDTH,1,NPOS);
    struct ggml_tensor *pos=ggml_new_tensor_1d(ctx,GGML_TYPE_I32,NPOS);
    for(int p=0;p<NPOS;p++) {
        ((int32_t*)pos->data)[p]=p;
        for(int i=0;i<WIDTH;i++)((float*)x->data)[p*WIDTH+i]=(i<PAIRS)?1.0f:0.0f;
    }
    struct ggml_tensor *y=ggml_rope_ext(ctx,x,pos,NULL,WIDTH,GGML_ROPE_TYPE_NEOX,32768,
                                      base,1.0f,0.0f,1.0f,32.0f,1.0f);
    struct ggml_cgraph *graph=ggml_new_graph_custom(ctx,16,false);
    ggml_build_forward_expand(graph,y);
    if(ggml_graph_compute_with_ctx(ctx,graph,2)!=GGML_STATUS_SUCCESS)return 2;
    FILE *f=fopen(file,"rb"); if(!f)return 2;
    unsigned wrong=0,late=0,above512=0; int first_pos=-1,first_dim=-1;
    uint32_t first_got=0,first_want=0;
    for(int p=0;p<NPOS;p++) {
        uint32_t table[WIDTH],out[WIDTH];
        if(fread(table,4,WIDTH,f)!=WIDTH)return 2;
        memcpy(out,(const char*)y->data+(size_t)p*y->nb[2],sizeof(out));
        for(int i=0;i<PAIRS;i++)for(int cs=0;cs<2;cs++) {
            uint32_t got=out[i+cs*PAIRS], want=table[2*i+cs];
            if(got!=want) {
                if(!wrong){first_pos=p;first_dim=2*i+cs;first_got=got;first_want=want;}
                wrong++;late+=p>=256;above512+=p>=512;
            }
        }
    }
    if(fgetc(f)!=EOF || ferror(f))return 2;
    fclose(f); ggml_free(ctx);
    printf("{\"type\":\"%s\",\"positions\":%d,\"words\":%d,\"bit_mismatches\":%u,"
           "\"positions_256_plus_mismatches\":%u,\"positions_512_plus_mismatches\":%u,"
           "\"first_position\":%d,\"first_table_index\":%d,\"first_native\":\"%08" PRIx32 "\","
           "\"first_table\":\"%08" PRIx32 "\"}\n",name,NPOS,NPOS*WIDTH,wrong,late,above512,first_pos,first_dim,first_got,first_want);
    return wrong?1:0;
}
int main(int argc,char **argv) {
    if(argc!=3){fprintf(stderr,"native_rope rope-local.bin rope-global.bin\n");return 2;}
    int local=check_kind(argv[1],"local",10000.f);
    int global=check_kind(argv[2],"global",1000000.f);
    return local>global?local:global;
}
