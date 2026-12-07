#include "projection_iface.h"
#include "fixed_model.h"
#include "sample_oracle.h"
static void fc_abort(const char *reason) { GGML_ABORT("FC_FAIL reason=%s native_fallback=0",reason); }
/* Benchmark client owns one computation graph at a time. Shared result scratch
 * is reused only after every worker has crossed the publishing barrier. */
static uint8_t fc_act[8*64*34];
static int64_t fc_scores[4096*8];
static int fc_matmul(const struct ggml_compute_params *p,struct ggml_tensor *y){
    const char *mode=getenv("FC_PROJECTION");
    if(getenv("FC_REQUIRE_FULL_PL") && !strcmp(getenv("FC_REQUIRE_FULL_PL"),"1"))
        fc_abort("native_attention_vector_remaining");
    if (!mode || !strcmp(mode,"native")) return 0;
    int model=!strcmp(mode,"model");
    int split=!strcmp(mode,"spn");
    if (!model && !split && strcmp(mode,"prg")) fc_abort("unknown_transport");
    const struct ggml_tensor *w=y->src[0],*x=y->src[1];
    if(!w || !x || !strstr(w->name,".weight")) return 0;
    int head=!strcmp(w->name,"token_embd.weight") || !strcmp(w->name,"output.weight");
    if(!head && strncmp(w->name,"blk.",4)) fc_abort("unknown_projection_weight");
    if(head && y->op_params[15]==0x4b484831) {
        if(!model && (!getenv("KHH_ENABLE") || strcmp(getenv("KHH_ENABLE"),"1"))) fc_abort("khh1_required");
        if(!p->ith) fprintf(stderr,"FC_HEAD weight=%s implementation=khh1_delegated_check_head_counters\n",w->name);
        return 0;
    }
    if(head && !model) fc_abort("physical_head_requires_existing_khh1");
    const int K=(int)w->ne[0],R=(int)w->ne[1],B=(int)y->ne[1];
    if(w->type!=GGML_TYPE_Q8_0 || x->type!=GGML_TYPE_F32 || y->type!=GGML_TYPE_F32 ||
        (K!=640 && K!=1024 && K!=2048) || B<1 || B>128 || x->ne[0]!=K || x->ne[1]!=B ||
        x->ne[2]!=1 || x->ne[3]!=1 || w->ne[2]!=1 || w->ne[3]!=1 ||
        w->nb[1]!=(size_t)(34*K/32) || x->nb[0]!=4 || y->nb[0]!=4 || y->ne[0]!=R)
        fc_abort("projection_shape");
    fc_submit_fn submit=model?NULL:(fc_submit_fn)dlsym(RTLD_DEFAULT,"fc_submit_projection");
    typedef int (*spn_fn)(const char*,const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
    spn_fn spn=split?(spn_fn)dlsym(RTLD_DEFAULT,"fc_submit_projection_spn"):NULL;
    if(split && !spn) fc_abort("spn_provider_missing");
    if(!model && !split && !submit) fc_abort("prg_provider_missing");
    const char *audit_opt=getenv("FC_VERIFY");
    if(audit_opt && strcmp(audit_opt,"0") && strcmp(audit_opt,"1"))fc_abort("invalid_verify_flag");
    const int audit=audit_opt && !strcmp(audit_opt,"1");
    const int picked[]={0,R/2,R-1};
    unsigned checked=0;
    const unsigned blocks=K/32,step=34*blocks;
    for(int t0=0;t0<B;t0+=8){
        int bt=B-t0<8?B-t0:8;
        for(int t=p->ith;t<bt;t+=p->nth)
            type_traits_cpu[GGML_TYPE_Q8_0].from_float((const float*)((char*)x->data+(t0+t)*x->nb[1]),fc_act+t*step,K);
        ggml_barrier(p->threadpool);
        for(int r0=0;r0<R;r0+=4096){
            int rows=R-r0<4096?R-r0:4096;
            const uint8_t *weight=(const uint8_t*)w->data+r0*w->nb[1];
            if(model) {
                for(int r=p->ith;r<rows;r+=p->nth)for(int t=0;t<bt;t++)
                    if(fc_q40(weight+r*step,fc_act+t*step,blocks,&fc_scores[r*bt+t])) fc_abort("model_arithmetic");
            } else if(!p->ith) {
                struct fc_stats st={0};
                if((split ? spn(w->name,weight,fc_act,blocks,rows,bt,fc_scores,&st) :
                    submit(weight,fc_act,blocks,rows,bt,fc_scores,&st)) || st.flags ||
                    st.out_bytes!=8u*rows*bt || !st.b_responses || !st.cycles)
                    fc_abort("physical_transfer");
                fprintf(stderr,"FC_DMA name=%s B=%d rows=%d blocks=%u input=%u output=%u cycles=%u responses=%u staging_ns=%llu ioctl_ns=%llu copy_ns=%llu\n",
                        w->name,bt,rows,blocks,st.in_bytes,st.out_bytes,st.cycles,st.b_responses,
                        (unsigned long long)st.pack_ns,(unsigned long long)st.ioctl_ns,(unsigned long long)st.return_ns);
            }
            ggml_barrier(p->threadpool);
            if(audit && !p->ith) {
                for(unsigned i=0;i<3;i++){
                    const int row=picked[i]-r0;
                    if(row<0 || row>=rows)continue;
                    for(int t=0;t<bt;t++){
                        if(!fc_sample_oracle(weight+row*step,fc_act+t*step,blocks,fc_scores[row*bt+t]))
                            fc_abort("sample_q40_mismatch");
                        checked++;
                    }
                }
            }
            for(int t=p->ith;t<bt;t+=p->nth){
                float *dest=(float*)((char*)y->data+(t0+t)*y->nb[1])+r0;
                for(int r=0;r<rows;r++)dest[r]=ldexpf((float)fc_scores[r*bt+t],-40);
            }
            ggml_barrier(p->threadpool);
        }
    }
    if(audit && !p->ith){
        if(checked!=3u*B)fc_abort("missing_samples");
        fprintf(stderr,"FC_CHECK tensor=%s rows_checked=3 positions=%d samples=%u errors=0\n",w->name,B,checked);
    }
    if(!p->ith)fprintf(stderr,"FC_PROJECTION tensor=%s K=%d rows=%d positions=%d transport=%s commands=%d native_fallback=0\n",w->name,K,R,B,
            model?"software_q40":split?"physical_spn":"physical_prg",((R+4095)/4096)*((B+7)/8));
    return 1;
}
