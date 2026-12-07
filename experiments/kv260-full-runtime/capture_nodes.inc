#include "ggml-cpu.h"
#include <cinttypes>
static FILE *nodes,*payload;
static unsigned seq;
static void dims(FILE *fp,const ggml_tensor *t) {
    fprintf(fp,"%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64,t->ne[0],t->ne[1],t->ne[2],t->ne[3]);
}
static bool observe(ggml_tensor *t,bool ask,void*) {
    if(ask) return true;
    const unsigned id=seq++;
    fprintf(nodes,"%d\t%u\t%s\t%s\t%s\t",graph_index,id,ggml_op_name(t->op),t->name,ggml_type_name(t->type));
    dims(nodes,t);
    fprintf(nodes,"\t%zu,%zu,%zu,%zu",t->nb[0],t->nb[1],t->nb[2],t->nb[3]);
    for(int k=0;k<GGML_MAX_SRC;k++) {
        auto *s=t->src[k];if (!s) continue;
        fprintf(nodes,"\t%d:%s:%s:",k,s->name,ggml_type_name(s->type));dims(nodes,s);
        fprintf(nodes,":%zu,%zu,%zu,%zu",s->nb[0],s->nb[1],s->nb[2],s->nb[3]);
    }
    fputc('\n',nodes);
    bool proj=t->op==GGML_OP_MUL_MAT && t->src[0] && t->src[1] &&
        (strstr(t->src[0]->name,".weight")!=nullptr) && t->src[1]->type==GGML_TYPE_F32 &&
        t->type==GGML_TYPE_F32;
    if(proj) {
        const auto *x=t->src[1]; if(x->nb[0]!=4 || x->ne[0]%32 || x->ne[2]*x->ne[3]!=1 || t->nb[0]!=4 || t->ne[2]*t->ne[3]!=1) throw std::runtime_error("projection geometry");
        int k=(int)x->ne[0],r=(int)t->ne[0],b=(int)t->ne[1];
        uint32_t h[]={(uint32_t)graph_index,id,(uint32_t)k,(uint32_t)r,(uint32_t)b}; fwrite(h,sizeof(h),1,payload);
        std::vector<uint8_t> packed(k/32*34);
        for(int j=0;j<b;j++) {
            const auto *in=(const float*)((const char*)x->data+j*x->nb[1]);
            ggml_get_type_traits_cpu(GGML_TYPE_Q8_0)->from_float(in,packed.data(),k);
            if(fwrite(packed.data(),1,packed.size(),payload)!=packed.size()) throw std::runtime_error("activation capture");
        }
        for(int j=0;j<b;j++) if(fwrite((const char*)t->data+j*t->nb[1],sizeof(float),r,payload)!=(size_t)r) throw std::runtime_error("result capture");
    }
    return true;
}
