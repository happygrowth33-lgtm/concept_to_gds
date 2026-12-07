// Vocab-only tokenizer for both modes. Native mathematical reference is optional and isolated.
#include "llama.h"
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <limits>
struct native_session { llama_model *model; llama_context *ctx; const llama_vocab *vocab; int next; };
extern "C" native_session *res_open(const char *path,int math){
    llama_backend_init(); auto mp=llama_model_default_params();mp.n_gpu_layers=0;mp.vocab_only=!math;
    auto *m=llama_model_load_from_file(path,mp); if(!m)return nullptr;
    auto*s=new native_session{m,nullptr,llama_model_get_vocab(m),0};
    if(math){auto cp=llama_context_default_params();cp.n_ctx=2048;cp.n_batch=1;cp.n_ubatch=1;cp.n_threads=3;cp.n_threads_batch=3;
        s->ctx=llama_init_from_model(m,cp);if(!s->ctx){llama_model_free(m);delete s;return nullptr;}}
    return s;
}
extern "C" int res_tokenize(native_session*s,const char*p,int len,int32_t*out,int n){return llama_tokenize(s->vocab,p,len,out,n,true,false);}
extern "C" int res_piece(native_session*s,int32_t token,char *dst,int n){return llama_token_to_piece(s->vocab,token,dst,n,0,false);}
extern "C" int res_eog(native_session*s,int32_t token){return llama_vocab_is_eog(s->vocab,token);}
extern "C" int res_reference_token(native_session*s,int32_t id,int pos,int gather,int32_t *winner){
    if(!s->ctx || pos!=s->next || id<0 || id>=llama_vocab_n_tokens(s->vocab))return -1;
    auto b=llama_batch_get_one(&id,1);int rc=llama_decode(s->ctx,b);if(rc)return rc;
    llama_synchronize(s->ctx);s->next++;*winner=-1;
    if(!gather)return 0;
    // The first index wins a tie. An invalid logit invalidates the reference job.
    const float*logits=llama_get_logits_ith(s->ctx,-1);if(!logits)return -2;
    int best=0;for(int i=0;i<llama_vocab_n_tokens(s->vocab);i++){
        if(!std::isfinite(logits[i]))return -3;
        if(logits[i]>logits[best])best=i;
    }
    *winner=best;return 0;
}
extern "C" void res_close(native_session*s){if(s){if(s->ctx)llama_free(s->ctx);llama_model_free(s->model);delete s;}}
