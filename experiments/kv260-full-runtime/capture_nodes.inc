#include "ggml-cpu.h"
#include <cinttypes>
static FILE *nodes,*payload;
static unsigned seq;
static void dims(FILE *fp,const ggml_tensor *t) {
    fprintf(fp,"%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64,t->ne[0],t->ne[1],t->ne[2],t->ne[3]);
}
static void dump_bytes(const std::string& path,const void *data,size_t size) {
    FILE *f=fopen(path.c_str(),"wb");
    if(!f || fwrite(data,1,size,f)!=size || fclose(f))throw std::runtime_error("gather capture");
}
static void gather(const ggml_tensor *t, unsigned id){
    const char *prefix=getenv("FC_CAPTURE_GATHER");
    if(!prefix || t->op!=GGML_OP_GET_ROWS)return;
    const auto *src=t->src[0],*indices=t->src[1];
    if(!src || !indices || indices->type!=GGML_TYPE_I32 || t->type!=GGML_TYPE_F32 ||
       !ggml_is_contiguous(indices) || !ggml_is_contiguous(t))throw std::runtime_error("gather geometry");
    const std::string base=std::string(prefix)+".g"+std::to_string(graph_index)+".s"+std::to_string(id);
    dump_bytes(base+".i32",indices->data,ggml_nbytes(indices));dump_bytes(base+".out.f32",t->data,ggml_nbytes(t));
    if(src->type==GGML_TYPE_F32) {
        if(!ggml_is_contiguous(src))throw std::runtime_error("strided source");
        dump_bytes(base+".in.f32",src->data,ggml_nbytes(src));
    } else if(src->type==GGML_TYPE_Q8_0) {
        const int32_t *idx=(const int32_t*)indices->data;
        for(int64_t i=0;i<ggml_nelements(indices);i++){
            if(idx[i]<0 || idx[i]>=src->ne[1])throw std::runtime_error("embedded token");
            dump_bytes(base+".vocab"+std::to_string(idx[i])+".q8",(const char*)src->data+idx[i]*src->nb[1],ggml_row_size(src->type,src->ne[0]));
        }
    } else throw std::runtime_error("gather source");
}
static void store_lanes(const ggml_tensor *t,unsigned id){
    const char *prefix=getenv("FC_CAPTURE_KV_STORE");
    if(!prefix || t->op!=GGML_OP_SET_ROWS)return;
    const auto *v=t->src[0],*idx=t->src[1];
    if(!v || !idx || v->type!=GGML_TYPE_F32 || t->type!=GGML_TYPE_F16 || idx->type!=GGML_TYPE_I64 ||
       idx->ne[0]!=v->ne[1] || v->nb[0]!=4 || t->nb[0]!=2 || v->ne[0]!=256)throw std::runtime_error("cache capture geometry");
    const std::string base=std::string(prefix)+".g"+std::to_string(graph_index)+".s"+std::to_string(id);
    std::vector<float> orig(v->ne[1]*256);
    std::vector<uint16_t> stored(v->ne[1]*256);
    std::vector<int64_t> where(v->ne[1]);
    for(int64_t j=0;j<v->ne[1];j++){
        int64_t at;memcpy(&at,(const char*)idx->data+j*idx->nb[0],8);
        if(at<0 || at>=t->ne[1])throw std::runtime_error("cache row index");
        where[j]=at;
        memcpy(&orig[j*256],(const char*)v->data+j*v->nb[1],256*4);
        memcpy(&stored[j*256],(const char*)t->data+at*t->nb[1],256*2);
    }
    dump_bytes(base+".rows.i64",where.data(),where.size()*8);
    dump_bytes(base+".input.f32",orig.data(),orig.size()*4);
    dump_bytes(base+".stored.f16",stored.data(),stored.size()*2);
}
static bool observe(ggml_tensor *t,bool ask,void*) {
    if(ask) return true;
    const unsigned id=seq++;gather(t,id);store_lanes(t,id);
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
