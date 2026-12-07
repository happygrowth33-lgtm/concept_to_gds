/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include "prj4_resident.h"
#include "projection_iface.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <linux/if_alg.h>
#include <sys/socket.h>
#include <sys/sysmacros.h>
#endif

struct tensor {const char *name; unsigned blocks,rows,offset,packed; const char *sha;};
static const struct tensor cat[]={
#include "catalog.inc"
};
_Static_assert(sizeof(cat)/sizeof(*cat)==PRJ4_R_SLOTS,"fixed catalog size");
#define MODEL_BYTES 291543744U
#define MODEL_SHA "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
static const uint8_t *bound[PRJ4_R_SLOTS];
static const uint8_t *model;
static struct stat identity;
static struct prj4_r_state bank;
static int fd=-1,sticky_error;
static bool resident;
static pid_t owner;
static unsigned spin_us;
static uint64_t seq, expected_command_copies;
static uint64_t copy_initial, copy_prepared, last_command_total;
static bool counter_available, prepared, finished, probe_each;
static int finish_error;
static int64_t scores[4096];
static pthread_mutex_t mutex=PTHREAD_MUTEX_INITIALIZER;

#ifdef R4_TEST
extern int r4_open(void);
extern int r4_ioctl(int,unsigned long,void *);
extern ssize_t r4_read(int,void *,size_t);
extern int r4_close(int);
#else
#define r4_open() open(PRJ4_DEVICE,O_RDWR|O_CLOEXEC)
#define r4_ioctl ioctl
#define r4_read read
#define r4_close close
#endif

static uint64_t now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}
static int fail(int e){errno=e;return -1;}
static int verify_file(const uint8_t *p)
{
    uint8_t digest[32];
#ifdef __APPLE__
    if(!CC_SHA256(p,MODEL_BYTES,digest))return fail(EIO);
#else
    struct sockaddr_alg addr={.salg_family=AF_ALG,.salg_type="hash",.salg_name="sha256"};
    int a=socket(AF_ALG,SOCK_SEQPACKET|SOCK_CLOEXEC,0);
    if(a<0)return -1;
    int op=-1,err=0;
    if(bind(a,(void*)&addr,sizeof(addr)) || (op=accept4(a,NULL,NULL,SOCK_CLOEXEC))<0)err=errno;
    for(unsigned off=0;!err && off<MODEL_BYTES;){
        unsigned n=MODEL_BYTES-off;
        if(n>(1<<20))n=1<<20;
        ssize_t sent=send(op,p+off,n,off+n<MODEL_BYTES?MSG_MORE:0);
        if(sent!=(ssize_t)n)err=sent<0?errno:EIO;
        off+=n;
    }
    if(!err && read(op,digest,sizeof(digest))!=(ssize_t)sizeof(digest))err=EIO;
    if(op>=0)close(op);
    close(a);
    if(err)return fail(err);
#endif
    char hex[65];
    for(unsigned n=0;n<32;n++)snprintf(hex+2*n,3,"%02x",digest[n]);
    return strcmp(hex,MODEL_SHA)?fail(EBADMSG):0;
}

static void cleanup(void)
{
    if(fd>=0)r4_close(fd);
    fd=-1;
    if(model)munmap((void*)model,MODEL_BYTES);
    model=NULL;
}

static bool valid_bank(const struct prj4_r_state *s,uint64_t runs)
{
    return s->epoch==bank.epoch && s->epoch && s->sealed==1 && s->slots_loaded==PRJ4_R_SLOTS &&
        s->load_weight_user_bytes==PRJ4_R_BYTES && !s->warm_weight_user_bytes && s->resident_runs==runs;
}

static int upload(void)
{
    if(r4_ioctl(fd,PRJ4_R_BEGIN,&bank)<0)return -1;
    if(!bank.epoch || bank.sealed || bank.slots_loaded || bank.load_weight_user_bytes ||
       bank.warm_weight_user_bytes || bank.resident_runs)return fail(EPROTO);
    for(unsigned i=0;i<PRJ4_R_SLOTS;i++){
        struct prj4_r_load l={.epoch=bank.epoch,.slot=i,.weight=(uintptr_t)(model+cat[i].offset),
            .gguf_offset=cat[i].offset,.rows=cat[i].rows,.blocks=cat[i].blocks};
        if(r4_ioctl(fd,PRJ4_R_LOAD,&l)<0)return -1;
    }
    struct prj4_r_state sealed={.epoch=bank.epoch};
    if(r4_ioctl(fd,PRJ4_R_SEAL,&sealed)<0)return -1;
    if(!valid_bank(&sealed,0))return fail(EPROTO);
    bank=sealed;
    return 0;
}

static int prepare(void)
{
    const char *mode=getenv("FC_PRJ4_WEIGHTS"),*path=getenv("FC_PRJ4_MODEL"),*spin=getenv("FC_PRJ4_SPIN_US");
    if(finished)return fail(ESHUTDOWN);
    if(sticky_error)return fail(sticky_error);
    if(fd>=0)return owner==getpid()?0:fail(EPERM);
    uint64_t t0=now(),t1,t2;
    if(!mode || (strcmp(mode,"resident") && strcmp(mode,"per_call")) || !path || path[0]!='/')return fail(EINVAL);
    resident=!strcmp(mode,"resident");
    if(spin){
        char *end;
        unsigned long n=strtoul(spin,&end,10);
        if(!*spin || *end || n>PRJ4_R_MAX_SPIN_US || (n&&!resident))return fail(EINVAL);
        spin_us=(unsigned)n;
    }
    int m=open(path,O_RDONLY|O_CLOEXEC);
    if(m<0)return -1;
    if(fstat(m,&identity)<0 || !S_ISREG(identity.st_mode) || identity.st_size!=MODEL_BYTES){
        close(m);return fail(EINVAL);
    }
    void *v=mmap(NULL,MODEL_BYTES,PROT_READ,MAP_PRIVATE,m,0);
    int e=errno;
    close(m);
    if(v==MAP_FAILED)return fail(e);
    model=v;
    if(verify_file(model)<0)goto error;
    t1=now();
    fd=r4_open();
    if(fd<0)goto error;
    owner=getpid();
    struct prj4_info info={0};
    if(r4_ioctl(fd,PRJ4_INFO,&info)<0)goto error;
    if(info.abi!=PRJ4_ABI || info.workers!=4 || info.max_rows!=4096 ||
       info.leaf_cap!=PRJ4_LEAF_CAP || !info.pl_hz){errno=EPROTO;goto error;}
    const char *require=getenv("FC_PRJ4_REQUIRE_COPY_TOTAL");
    if(require && strcmp(require,"0") && strcmp(require,"1")){errno=EINVAL;goto error;}
    const char *each=getenv("FC_PRJ4_PROBE_EACH");
    if(each && strcmp(each,"0") && strcmp(each,"1")){errno=EINVAL;goto error;}
    probe_each=each && !strcmp(each,"1");
    if(r4_ioctl(fd,PRJ4_GET_COPY_TOTAL,&copy_initial)<0){
        int lost=errno;
        fprintf(stderr,"FC_PRJ4_COPY_UNAVAILABLE phase=initial errno=%d\n",lost);
        if(lost!=ENOTTY || probe_each || !require || strcmp(require,"0")){errno=lost;goto error;}
    }else counter_available=true;
    t2=now();
    if(resident && upload()<0)goto error;
    if(counter_available){
        if(r4_ioctl(fd,PRJ4_GET_COPY_TOTAL,&copy_prepared)<0)goto error;
        if(copy_prepared<copy_initial || copy_prepared-copy_initial!=(resident?PRJ4_R_BYTES:0)){
            errno=EPROTO;goto error;
        }
    }
    last_command_total=copy_prepared;
    if(counter_available)
        fprintf(stderr,"FC_PRJ4_COPY_PREPARED mode=%s source=kernel_ioctl initial_total=%"PRIu64" prepared_total=%"PRIu64" stage_weight_user_bytes=%"PRIu64" probe_each=%u\n",
                mode,copy_initial,copy_prepared,copy_prepared-copy_initial,probe_each);
    prepared=true;
    uint64_t end=now();
    fprintf(stderr,"FC_PRJ4_STAGE mode=%s gguf_sha256=%s slots=%u host_weight_bytes=%"PRIu64
            " epoch=%"PRIu64" hash_ns=%"PRIu64" open_ns=%"PRIu64" stage_ns=%"PRIu64" cold_ns=%"PRIu64" spin_us=%u\n",
            mode,MODEL_SHA,bank.slots_loaded,(uint64_t)bank.load_weight_user_bytes,(uint64_t)bank.epoch,
            t1-t0,t2-t1,end-t2,end-t0,spin_us);
    return 0;
error:
    e=errno;
    if(counter_available){
        uint64_t total;
        if(!r4_ioctl(fd,PRJ4_GET_COPY_TOTAL,&total) && total>=copy_initial)
            fprintf(stderr,"FC_PRJ4_COPY_ABORT source=kernel_ioctl initial_total=%"PRIu64" final_total=%"PRIu64" stage_weight_user_bytes=%"PRIu64" error=%d\n",
                    copy_initial,total,total-copy_initial,e);
    }
    cleanup();return fail(e);
}
int fc_prj4_prepare(void)
{
    pthread_mutex_lock(&mutex);
    int rc=prepare(), e=errno;
    if(rc<0 && !sticky_error)sticky_error=e;
    pthread_mutex_unlock(&mutex);
    errno=e;return rc;
}
__attribute__((constructor)) static void start(void)
{
    if(getenv("FC_PRJ4_WEIGHTS") && fc_prj4_prepare()<0)
        fprintf(stderr,"FC_PRJ4_STAGE_ERROR errno=%d\n",errno);
}
/* Finish the owning file's measurement once. The explicit entry point lets
 * qualification reject a missing receipt before process exit. */
int fc_prj4_finish(void)
{
    pthread_mutex_lock(&mutex);
    if(finished){
        int e=finish_error;
        pthread_mutex_unlock(&mutex);
        return e?fail(e):0;
    }
    if(!prepared || owner!=getpid()){
        int e=sticky_error?sticky_error:ENXIO;
        pthread_mutex_unlock(&mutex);
        return fail(e);
    }
    finished=true;
    int err=sticky_error;
    uint64_t total=0;
    const char *mode=resident?"resident":"per_call";
    if(!counter_available){
        fprintf(stderr,"FC_PRJ4_COPY_FINAL mode=%s source=unavailable valid=0 commands=%"PRIu64" errno=%d\n",
                mode,seq,ENOTTY);
    }else if(r4_ioctl(fd,PRJ4_GET_COPY_TOTAL,&total)<0){
        err=errno;
        fprintf(stderr,"FC_PRJ4_COPY_FINAL mode=%s source=kernel_ioctl valid=0 commands=%"PRIu64" errno=%d\n",
                mode,seq,err);
    }else if(total<copy_prepared){
        err=EPROTO;
        fprintf(stderr,"FC_PRJ4_COPY_FINAL mode=%s source=kernel_ioctl valid=0 commands=%"PRIu64" initial_total=%"PRIu64" prepared_total=%"PRIu64" final_total=%"PRIu64" errno=%d\n",
                mode,seq,copy_initial,copy_prepared,total,err);
    }else{
        uint64_t delta=total-copy_prepared;
        if(delta!=expected_command_copies && !err)err=EPROTO;
        fprintf(stderr,"FC_PRJ4_COPY_FINAL mode=%s source=kernel_ioctl valid=%d commands=%"PRIu64" initial_total=%"PRIu64" prepared_total=%"PRIu64" final_total=%"PRIu64" stage_weight_user_bytes=%"PRIu64" command_weight_user_bytes=%"PRIu64" expected_command_weight_bytes=%"PRIu64" errno=%d\n",
                mode,!err,seq,copy_initial,copy_prepared,total,copy_prepared-copy_initial,delta,expected_command_copies,err);
    }
    finish_error=err;
    cleanup();
    pthread_mutex_unlock(&mutex);
    return err?fail(err):0;
}
__attribute__((destructor)) static void finish(void)
{
    if(prepared && owner==getpid())(void)fc_prj4_finish();
    else cleanup();
}

#ifndef __APPLE__
/* Translate an immutable read-only GGML file mapping to its GGUF offset. */
static int file_slot(const uint8_t *w,unsigned L,unsigned R)
{
    FILE *maps=fopen("/proc/self/maps","r");
    if(!maps)return -1;
    uintptr_t address=(uintptr_t)w;
    char line[512],perm[5];int result=-1;
    while(fgets(line,sizeof(line),maps)){
        unsigned long lo,hi,off,inode;unsigned ma,mi;
        if(sscanf(line,"%lx-%lx %4s %lx %x:%x %lu",&lo,&hi,perm,&off,&ma,&mi,&inode)!=7 ||
           address<lo || address>=hi || (uintptr_t)34*L*R>hi-address)continue;
        if(perm[0]=='r' && perm[1]=='-' && makedev(ma,mi)==identity.st_dev && inode==identity.st_ino){
            uint64_t pos=(uint64_t)off+address-lo;
            for(unsigned i=0;i<PRJ4_R_SLOTS;i++)
                if(cat[i].offset==pos && cat[i].blocks==L && cat[i].rows==R){result=i;break;}
        }
        break;
    }
    fclose(maps);
    return result;
}
#endif
static int identify(const char *name,const uint8_t *w,unsigned L,unsigned R)
{
    bool generic=!strcmp(name,"join_next_FC_DMA");
    int slot=-1;
    for(unsigned i=0;i<PRJ4_R_SLOTS;i++)
        if(bound[i]==w){slot=i;break;}
#ifndef __APPLE__
    if(slot<0)slot=file_slot(w,L,R);
#endif
    if(slot<0){
        /* A separate GGML allocation is accepted only on an exact comparison
         * against a projection in the verified GGUF. Ambiguity fails closed. */
        for(unsigned i=0;i<PRJ4_R_SLOTS;i++){
            if(cat[i].blocks!=L || cat[i].rows!=R || (!generic && strcmp(name,cat[i].name)))continue;
            if(!memcmp(w,model+cat[i].offset,(size_t)34*L*R)){
                if(slot>=0)return fail(EBADMSG);
                slot=i;
            }
        }
    }
    if(slot<0 || cat[slot].blocks!=L || cat[slot].rows!=R ||
       (!generic && strcmp(name,cat[slot].name)))return fail(EBADMSG);
    bound[slot]=w;
    return slot;
}
static int validate(const struct prj4_job *j,unsigned L,unsigned R,struct fc_stats *s)
{
    unsigned pairs=(R+1)/2, q=pairs/4, extra=pairs%4, mask=0;
    for(unsigned p=0;p<4;p++){
        const struct prj4_child *c=&j->child[p];
        unsigned first=2*(p*q+(p<extra?p:extra));
        unsigned count=2*(q+(p<extra));
        if(first>=R)count=0;else if(count>R-first)count=R-first;
        unsigned act=(34*L+15)&~15u, wt=(34*L*count+15)&~15u, beats=(count+1)/2;
        if(!count || c->count!=count || c->first!=first || c->status!=2 || !c->cycles ||
           c->flags || c->write_fault || c->act_beats!=act/16 || c->weight_beats!=wt/16 ||
           c->bytes!=act+wt || c->write_bytes!=8*count || c->rows_done!=count || c->emitted!=count ||
           c->b_responses<(beats+15)/16 || c->b_responses>beats)return fail(EPROTO);
        mask|=1U<<p;
        if(s->cycles<c->cycles)s->cycles=c->cycles;
        s->in_bytes+=c->bytes;s->out_bytes+=c->write_bytes;s->b_responses+=c->b_responses;
    }
    if(j->launched_mask!=mask || j->completed_mask!=mask || j->valid_mask!=mask || s->out_bytes!=8*R)
        return fail(EPROTO);
    return 0;
}

int fc_submit_body4(const char *name,const uint8_t *weights,const uint8_t *act,
                    unsigned L,unsigned R,unsigned B,int64_t *out,struct fc_stats *stats)
{
    if(!name || !weights || !act || !out || !stats || B!=1 || (L!=20 && L!=32 && L!=64) ||
       !R || R>4096)return fail(EINVAL);
    pthread_mutex_lock(&mutex);
    int rc=-1;
    if(prepare()<0)goto done;
    int i=identify(name,weights,L,R);
    if(i<0)goto done;
    struct prj4_r_run run={.epoch=bank.epoch,.slot=(unsigned)i,.spin_us=spin_us};
    struct prj4_job *j=&run.job;
    j->weights=resident?0:(uintptr_t)weights;
    j->activation=(uintptr_t)act;j->rows=R;j->blocks=L;j->batch=B;
    uint64_t start_ns=now();
    if(r4_ioctl(fd,resident?PRJ4_R_RUN:PRJ4_SUBMIT,resident?(void*)&run:(void*)j)<0)goto done;
    struct fc_stats s={.ioctl_ns=now()-start_ns,.pack_ns=j->stage_ns};
    if(probe_each){
        uint64_t total;
        if(r4_ioctl(fd,PRJ4_GET_COPY_TOTAL,&total)<0)goto done;
        unsigned expected=resident?0:34*L*R;
        if(total<last_command_total){errno=EPROTO;goto done;}
        uint64_t delta=total-last_command_total;
        fprintf(stderr,"FC_PRJ4_COPY_CMD seq=%"PRIu64" source=kernel_ioctl before_total=%"PRIu64" after_total=%"PRIu64" command_weight_user_bytes=%"PRIu64" valid=%d\n",
                seq+1,last_command_total,total,delta,delta==expected);
        if(delta!=expected){errno=EPROTO;goto done;}
        last_command_total=total;
    }
    if(resident && !valid_bank(&run.state,bank.resident_runs+1)){errno=EPROTO;goto done;}
    if(validate(j,L,R,&s)<0)goto done;
    uint64_t read_ns=now();
    ssize_t n=r4_read(fd,scores,8U*R);
    if(n!=(ssize_t)(8U*R)){if(n>=0)errno=EPROTO;goto done;}
    s.return_ns=now()-read_ns;
    if(resident)bank=run.state;
    seq++;
    unsigned act_bytes=0,wt_bytes=0,host_weights=resident?0:34*L*R;
    expected_command_copies+=host_weights;
    for(unsigned p=0;p<4;p++){
        const struct prj4_child *c=&j->child[p];
        act_bytes+=16*c->act_beats;wt_bytes+=16*c->weight_beats;
        fprintf(stderr,"FC_BODY4_CHILD seq=%"PRIu64" port=%u start=%u rows=%u cycles=%u input_bytes=%u act_read=%u weight_read=%u output_bytes=%u b_responses=%u\n",
                seq,p,c->first,c->count,c->cycles,c->bytes,16*c->act_beats,16*c->weight_beats,c->write_bytes,c->b_responses);
    }
    fprintf(stderr,"FC_BODY4 seq=%"PRIu64" tensor=%s blocks=%u rows=%u mask=%u act_read=%u weight_read=%u input_stage_bytes=%u output_bytes=%u stage_ns=%"PRIu64" command_ns=%"PRIu64" read_ns=%"PRIu64" mode=%s slot=%u epoch=%"PRIu64" host_weight_bytes=%u host_weight_source=api_geometry host_activation_bytes=%u resident_state_applicable=%u warm_weight_user_bytes=%"PRIu64" resident_runs=%"PRIu64"\n",
            seq,cat[i].name,L,R,j->valid_mask,act_bytes,wt_bytes,host_weights+34*L,s.out_bytes,
            (uint64_t)j->stage_ns,(uint64_t)j->command_ns,s.return_ns,resident?"resident":"per_call",i,
            (uint64_t)bank.epoch,host_weights,34*L,resident?1U:0U,(uint64_t)bank.warm_weight_user_bytes,(uint64_t)bank.resident_runs);
    memcpy(out,scores,8U*R);*stats=s;rc=0;
done:
    if(rc<0){
        int e=errno;
        fprintf(stderr,"FC_BODY4_ERROR seq=%"PRIu64" tensor=%s errno=%d\n",seq+1,name,e);
        sticky_error=e;errno=e;
    }
    {int e=errno;pthread_mutex_unlock(&mutex);errno=e;}
    return rc;
}
