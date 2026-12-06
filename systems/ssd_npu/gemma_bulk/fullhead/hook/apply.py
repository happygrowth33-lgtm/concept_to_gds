"""Apply the KHH1 greedy-only path to a disposable copy of the pinned sources."""
from pathlib import Path
import shutil,sys
root,client=map(Path,sys.argv[1:])
here=Path(__file__).resolve().parent
def replace(p,old,new):
    s=p.read_text()
    if s.count(old)!=1: raise ValueError(f"unexpected source {p} / {old[:130]}")
    p.write_text(s.replace(old,new))
cpu=root/"ggml/src/ggml-cpu"
for n in ("khh_cpu.inc","q40_gate.c","q40_gate.h"): shutil.copy(here/n,cpu/n)
shutil.copy(here.parent/"khh_user.h",cpu/"khh_user.h")
c=cpu/"ggml-cpu.c"
needle="void ggml_compute_forward_mul_mat("
replace(c,needle,'#include "khh_cpu.inc"\n\n'+needle)
needle="    ggml_barrier(params->threadpool);\n\n#if GGML_USE_LLAMAFILE"
replace(c,needle,'''    ggml_barrier(params->threadpool);

    // Consumer is a private scalar greedy op. An ordinary logits tensor is never marked.
    if (dst->op_params[15]==KHH_MAGIC) {
        GGML_ASSERT(ne00==640 && ne01==262144 && ne11==1 && ne12==1 && ne13==1 &&
                    src0->type==GGML_TYPE_Q8_0 && vec_dot_type==GGML_TYPE_Q8_0 &&
                    src1->type==GGML_TYPE_F32 && nb01==680 && ggml_is_contiguous(src0));
        if (ith==0) {
            int phase;
            int id=khh_choose(src0->data,params->wdata,&phase);
            const char *check=getenv("KHH_VERIFY");
            dst->op_params[14]=id;
            dst->op_params[13]=(id>=0 && check && !strcmp(check,"1"));
            dst->op_params[12]=(int32_t)khh_stats[phase].errors;
            if(dst->op_params[13]) khh_stats[phase].full_check++;
        }
        ggml_barrier(params->threadpool);
        if(dst->op_params[14]>=0 && !dst->op_params[13]) return;
    }
#if GGML_USE_LLAMAFILE''')
c=root/"include/llama.h"
needle="        bool embeddings;  // if true, extract embeddings (together with logits)"
replace(c,needle,'        bool khh_greedy;  // project-local, dedicated token-only context\n'+needle)
needle='    LLAMA_API float * llama_get_logits(struct llama_context * ctx);'
replace(c,needle,'    LLAMA_API int32_t llama_khh_token(struct llama_context *ctx);\n'+needle)
c=root/"src/llama-cparams.h"
replace(c,"    bool kv_unified;","    bool khh_greedy;\n    bool kv_unified;")
c=root/"src/llama-context.h"
replace(c,'struct llama_context {','struct llama_context {\n    int32_t khh_token = -1;')
c=root/"src/llama-context.cpp"
replace(c,'#include "llama-context.h"','#include "llama-context.h"\n#include <atomic>')
needle='    cparams.embeddings       = params.embeddings;'
replace(c,needle,'''    // The DMA session, pinned scale table and reporting buffer belong to one specialized model per process.
    if (params.khh_greedy) {
        static std::atomic<bool> claimed(false);
        if (claimed.exchange(true)) throw std::runtime_error("a KHH1 greedy context already claimed this process");
    }
    cparams.khh_greedy = params.khh_greedy;
'''+needle)
needle='        /*.embeddings                  =*/ false,'
replace(c,needle,'        /*.khh_greedy                  =*/ false,\n'+needle)
needle='    const uint32_t n_outputs_all = balloc->get_n_outputs();'
replace(c,needle,needle+'''
    khh_token=-1;
    if(cparams.khh_greedy && (n_outputs_all!=1 || cparams.embeddings)) return -1;
''')
needle='        if (t_logits && n_outputs > 0) {'
replace(c,needle,'''        if (cparams.khh_greedy && n_outputs>0) {
            if (!t_logits || t_logits->type!=GGML_TYPE_I32 || ggml_nelements(t_logits)!=1)
                return -1;
            ggml_backend_tensor_get(t_logits,&khh_token,0,sizeof(khh_token));
            if (khh_token<0 || khh_token>=n_vocab) return -1;
        } else if (t_logits && n_outputs > 0) {''')
for sig in ['float * llama_context::get_logits() {','float * llama_context::get_logits_ith(int32_t i) {']:
    replace(c,sig,sig+'\n    if (cparams.khh_greedy) return nullptr;')
needle='float * llama_get_logits(llama_context * ctx) {'
replace(c,needle,'int32_t llama_khh_token(llama_context *ctx) { ctx->synchronize(); return ctx->khh_token; }\n\n'+needle)
c=root/"src/llama-model.cpp"
needle='struct llm_build_gemma3_iswa : public llm_graph_context {'
replace(c,needle,'''// Scalar result of a private head. The matrix's payload is read only on fallback
// or during qualification when the original native ggml matmul has completed.
static void khh_greedy_result(ggml_tensor *dst,int ith,int nth,void *userdata) {
    GGML_UNUSED(ith); GGML_UNUSED(nth); GGML_UNUSED(userdata);
    const ggml_tensor *src=dst->src[0];
    GGML_ASSERT(src->op_params[15]==0x4b484831);
    int id=src->op_params[14];
    if (id<0 || src->op_params[13]) {
        const float *scores=(const float*)src->data;
        int best=0;
        for (int i=1;i<262144;i++) if(scores[i]>scores[best]) best=i;
        if (id>=0 && best!=id) {
            fprintf(stderr,"KHH_MISMATCH certified=%d native=%d\\n",id,best);
            GGML_ABORT("KHH1 independent native audit failed");
        }
        id=best;
    }
    *(int32_t*)dst->data=src->op_params[12] ? -1 : id;
}

'''+needle)
start=c.read_text().index(needle)
end=c.read_text().index('struct llm_build_gemma3n_iswa',start)
s=c.read_text(); frag=s[start:end]
old='        cb(cur, "result_output", -1);'
assert frag.count(old)==1
frag=frag.replace(old,'''        if(cparams.khh_greedy && n_outputs==1) {
            GGML_ASSERT((!loras || loras->empty()) && cur->op==GGML_OP_MUL_MAT &&
                        cur->type==GGML_TYPE_F32 && ggml_nelements(cur)==262144 &&
                        cur->src[0]->type==GGML_TYPE_Q8_0 && cur->src[0]->ne[0]==640 &&
                        cur->src[0]->ne[1]==262144 &&
                        (!strcmp(cur->src[0]->name,"token_embd.weight") || !strcmp(cur->src[0]->name,"output.weight")));
            cur->op_params[15]=0x4b484831; cur->op_params[14]=-1;
            ggml_tensor *args[]={cur};
            cur=ggml_custom_4d(ctx0,GGML_TYPE_I32,1,1,1,1,args,1,khh_greedy_result,1,nullptr);
        }
'''+old)
c.write_text(s[:start]+frag+s[end:])
needle='    auto cp = llama_context_default_params();'
replace(client,needle,needle+'''
    const bool khh=option("KHH_ENABLE","0",{"0","1"})=="1";
    cp.khh_greedy=khh;
''')
for line,phase in [('    forward(ctx, &warm, 1);','warmup'),('    forward(ctx, prompt.data(), n);','prefill'),('    bool eog = false;','decode')]:
    replace(client,line,'    if (khh && setenv("KHH_PHASE","'+phase+'",1)) throw std::runtime_error("phase");\n'+line)
replace(client,'        auto token = native_sampler','        auto token = khh ? llama_khh_token(ctx) : native_sampler')

needle='    llama_memory_clear(llama_get_memory(ctx), true);'
replace(client,needle,'''    if (khh && (llama_get_logits(ctx)!=nullptr || llama_get_logits_ith(ctx,-1)!=nullptr))
        throw std::runtime_error("token-only context exposed logits");
'''+needle)
