// Capture the layer-0 post-RoPE and native flash-attention boundary.
#include "llama.h"
#include "ggml.h"
#include <cstdio>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

static FILE* out;
static int graph_index;

static int covered;

static bool wanted(const ggml_tensor* t) {
    return (t->op == GGML_OP_ROPE &&
            (strcmp(t->name, "Qcur-0")==0 || strcmp(t->name, "Kcur-0")==0)) ||
           (t->op == GGML_OP_FLASH_ATTN_EXT && strcmp(t->name,"__fattn__-0")==0);
}

static float get(const ggml_tensor* t, int i, int j, int k) {
    const char* data=static_cast<const char*>(t->data) + i*t->nb[0]+j*t->nb[1]+k*t->nb[2];
    if(t->type==GGML_TYPE_F32) {float v; memcpy(&v,data,4); return v;}
    if(t->type==GGML_TYPE_F16) {ggml_fp16_t v; memcpy(&v,data,2); return ggml_fp16_to_fp32(v);}
    if(t->type==GGML_TYPE_I32) {int32_t v; memcpy(&v,data,4); return float(v);}
    throw std::runtime_error("unexpected captured tensor type");
}

static void emit(const char* name,const ggml_tensor* t,int a,int b,int c) {
    if(a>t->ne[0] || b>t->ne[1] || c>t->ne[2] || t->ne[3]!=1)
        throw std::runtime_error("invalid slice");
    char tag[32]={}; strncpy(tag,name,sizeof(tag)-1);
    int32_t hdr[]={graph_index,(int32_t)t->type,a,b,c};
    fwrite(tag,1,sizeof(tag),out); fwrite(hdr,sizeof(int32_t),5,out);
    for(int k=0;k<c;k++) for(int j=0;j<b;j++) for(int i=0;i<a;i++) {
        float value=get(t,i,j,k);
        fwrite(&value,sizeof(value),1,out);
    }
}

static bool observe(ggml_tensor* t, bool ask, void*) {
    if(ask) return wanted(t);
    if(!wanted(t)) return true;
    if(t->op==GGML_OP_ROPE) {
        emit(t->name,t,t->ne[0],t->ne[1],t->ne[2]);
        if(strcmp(t->name,"Qcur-0")==0)
            emit("positions",t->src[1],t->ne[2],1,1);
        return true;
    }
    const ggml_tensor *q=t->src[0], *k=t->src[1], *v=t->src[2], *mask=t->src[3];
    int n=q->ne[1];
    covered+=n;
    float params[3]; memcpy(params,t->op_params,sizeof(params));
    if(params[0]!=1.0f || params[1]!=0.0f || params[2]!=0.0f || t->src[4]!=nullptr ||
       !mask || q->type!=GGML_TYPE_F32 || k->type!=GGML_TYPE_F16 || v->type!=GGML_TYPE_F16 ||
       q->ne[0]!=256 || q->ne[2]!=4 || k->ne[2]!=1 || v->ne[2]!=1)
        throw std::runtime_error("flash parameters");
    for(int j=0;j<n;j++) for(int i=covered;i<mask->ne[0];i++)
        if(get(mask,i,j,0)!=-INFINITY) throw std::runtime_error("visible padded KV cache");
    fprintf(stderr,"CAPTURE graph=%d keys=%d padded_keys=%lld query_positions=%d flash_scale=%g maxbias=%g softcap=%g mask=%s\n",
            graph_index,covered,(long long)mask->ne[0],n,params[0],params[1],params[2],ggml_type_name(mask->type));
    emit("query_scaled",q,256,n,4);
    emit("cache_k",k,256,covered,1); emit("cache_v",v,256,covered,1);
    emit("mask",mask,covered,n,1);
    emit("native_output",t,256,4,n);
    return true;
}

static void forward(llama_context* ctx, llama_token* tokens, int count) {
    if (llama_decode(ctx, llama_batch_get_one(tokens, count)) != 0)
        throw std::runtime_error("model forward failed");
    llama_synchronize(ctx);
    graph_index++;
}

int main(int argc, char** argv) try {
    if (argc != 5) throw std::runtime_error("usage: capture MODEL PROMPT COUNT OUTPUT");
    const int limit = std::stoi(argv[3]);
    out = fopen(argv[4], "wb");
    if (!out) throw std::runtime_error("cannot open output");
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    llama_backend_init();
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    auto cp = llama_context_default_params();
    cp.n_ctx = 256; cp.n_batch = 128; cp.n_ubatch = 128;
    cp.n_threads = 4; cp.n_threads_batch = 4;
    cp.cb_eval = observe;
    auto* ctx = llama_init_from_model(model, cp);
    if (!ctx) throw std::runtime_error("context init failed");
    const auto* vocab = llama_model_get_vocab(model);
    auto* sampler = llama_sampler_init_greedy();
    const std::string input(argv[2]);
    std::vector<llama_token> prompt(128), output;
    int n = llama_tokenize(vocab, input.data(), input.size(), prompt.data(), prompt.size(), true, false);
    if (n <= 0) throw std::runtime_error("invalid prompt");
    prompt.resize(n);
    forward(ctx, prompt.data(), n);
    for (int i = 0; i < limit; ++i) {
        auto token = llama_sampler_sample(sampler, ctx, -1);
        if (llama_vocab_is_eog(vocab, token)) break;
        output.push_back(token);
        if (i + 1 < limit) forward(ctx, &token, 1);
    }
    fclose(out);
    printf("{\"prompt_ids\":[");
    for (size_t i = 0; i < prompt.size(); ++i) printf("%s%d", i ? "," : "", prompt[i]);
    printf("],\"output_ids\":[");
    for (size_t i = 0; i < output.size(); ++i) printf("%s%d", i ? "," : "", output[i]);
    printf("]}\n");
    return 0;
} catch (const std::exception& err) {
    fprintf(stderr, "%s\n", err.what());
    return 1;
}
