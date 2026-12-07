// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "driver/spn1.h"
#include "projection_iface.h"
#include <errno.h>
#include <fcntl.h>
#include <linux/if_alg.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

struct spn_tensor {
    const char *name;
    unsigned blocks, rows, gguf_offset, packed_offset;
    const char *digest;
};
static const struct spn_tensor catalog[] = {
#include "spn_catalog.inc"
};
_Static_assert(sizeof(catalog)/sizeof(catalog[0])==SPN_MAX_TENSORS,"tensor count");
struct entry { const uint8_t *verified; uint64_t handle; bool resident; };
static struct entry cache[SPN_MAX_TENSORS];
static int fd=-1, stream_index=-1;
static struct spn_info info;
static pid_t owner;
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static int64_t scratch[SPN_MAX_ROWS*SPN_MAX_BATCH];
static unsigned long long serial;
#ifdef SPN_TEST
int mock_spn_open(void);
int mock_spn_ioctl(int, unsigned long, void *);
ssize_t mock_spn_read(int, void *, size_t);
void mock_spn_close(int);
#define device_open() mock_spn_open()
#define device_ioctl mock_spn_ioctl
#define device_read mock_spn_read
#define device_close mock_spn_close
#else
#define device_open() open(SPN_DEVICE,O_RDWR|O_CLOEXEC)
#define device_ioctl ioctl
#define device_read read
#define device_close close
#endif

static uint64_t ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}

static int fail(int e) { errno=e; return -1; }
static void reset_locked(void)
{
    if(fd>=0) device_close(fd);
    fd=-1;
    owner=0;
    stream_index=-1;
    serial=0;
    memset(cache,0,sizeof(cache));
}
/* End the immutable GGML mapping lifetime before the caller unloads it.
 * forked children must exec to start an independent benchmark session. */
void fc_spn_reset(void)
{
    pthread_mutex_lock(&lock);
    reset_locked();
    pthread_mutex_unlock(&lock);
}

static int digest_ok(const uint8_t *buf,size_t size,const char *expected)
{
    struct sockaddr_alg addr={.salg_family=AF_ALG,.salg_type="hash",.salg_name="sha256"};
    int alg=socket(AF_ALG,SOCK_SEQPACKET|SOCK_CLOEXEC,0);
    if(alg<0) return -1;
    int op=-1,rc=-1;
    if(bind(alg,(struct sockaddr*)&addr,sizeof(addr))) goto done;
    op=accept4(alg,NULL,NULL,SOCK_CLOEXEC);
    if(op<0) goto done;
    ssize_t n=send(op,buf,size,0);
    if(n<0) goto done;
    if((size_t)n!=size){errno=EIO;goto done;}
    unsigned char hash[32];
    if(read(op,hash,sizeof(hash))!=(ssize_t)sizeof(hash)){errno=EIO;goto done;}
    const char hex[]="0123456789abcdef";
    for(size_t i=0;i<sizeof(hash);i++)
        if(hex[hash[i]>>4]!=expected[2*i] || hex[hash[i]&15]!=expected[2*i+1]){
            errno=EBADMSG;goto done;
        }
    rc=0;
done:
    {int e=errno;if(op>=0)close(op);close(alg);errno=e;}
    return rc;
}

static int upload(unsigned i,const uint8_t *src,bool resident_only)
{
    const struct spn_tensor *t=&catalog[i];
    struct spn_load l={.src=(uintptr_t)src,.rows=t->rows,.blocks=t->blocks,.resident_only=resident_only};
    /* A failed streaming overwrite can revoke its old handle. */
    if(!resident_only && stream_index>=0){
        cache[stream_index].handle=0;
        stream_index=-1;
    }
    if(device_ioctl(fd,SPN_LOAD,&l)) return -1;
    if(!l.handle || l.resident>1 || (resident_only && !l.resident)) return fail(EPROTO);
    cache[i].handle=l.handle;
    cache[i].resident=l.resident;
    if(!l.resident)stream_index=(int)i;
    return 0;
}

static int stage_file_locked(const char *path,bool packed)
{
    int src=open(path,O_RDONLY|O_CLOEXEC);
    if(src<0)return -1;
    struct stat st;
    if(fstat(src,&st)<0){int e=errno;close(src);return fail(e);}
    size_t sz=packed?SPN_FULL_BYTES:291543744u;
    if(st.st_size!=(off_t)sz){close(src);return fail(EMSGSIZE);}
    uint8_t *map=mmap(NULL,sz,PROT_READ,MAP_PRIVATE,src,0);
    int e=errno;close(src);
    if(map==MAP_FAILED)return fail(e);
    unsigned long long transferred=0;
    unsigned loaded=0;
    int rc=0;
    for(unsigned i=0;i<SPN_MAX_TENSORS;i++){
        const struct spn_tensor *t=&catalog[i];
        const uint8_t *bytes=map+(packed?t->packed_offset:t->gguf_offset);
        unsigned n=34*t->rows*t->blocks;
        if(digest_ok(bytes,n,t->digest)){rc=-1;break;}
        if(upload(i,bytes,true)){
            if(errno==ENOSPC)continue;
            rc=-1;break;
        }
        loaded++;
        transferred+=n;
    }
    e=errno;munmap(map,sz);
    if(rc) return fail(e);
    fprintf(stderr,"FC_SPN_STAGE source=%s tensors=%u resident=%u host_weight_bytes=%llu bank_bytes=%u resident_capacity=%u\n",
            packed?"packed":"gguf",SPN_MAX_TENSORS,loaded,transferred,info.weight_bytes,info.resident_bytes);
    return 0;
}

static int start(void)
{
    if(fd>=0)return owner==getpid()?0:fail(EPERM);
    fd=device_open();
    if(fd<0)return -1;
    owner=getpid();
    int rc=device_ioctl(fd,SPN_INFO,&info);
    if(!rc && (info.tag!=SPN_TAG || info.prg_tag!=SPN_PRG_TAG || !info.pl_hz ||
        info.max_tensors!=SPN_MAX_TENSORS || info.output_bytes<sizeof(scratch) ||
        info.activation_bytes<8*64*34 || info.weight_bytes<(32U<<20) || info.weight_bytes>(128U<<20) ||
        info.resident_bytes!=info.weight_bytes-(info.weight_bytes<SPN_FULL_BYTES?SPN_STREAM_BYTES:0)))
        rc=fail(EPROTO);
    const char *packed=getenv("FC_SPN_STAGE_PACKED"),*gguf=getenv("FC_SPN_STAGE_GGUF");
    if(!rc && packed && gguf)rc=fail(EINVAL);
    if(!rc && (packed || gguf))rc=stage_file_locked(packed?packed:gguf,packed!=NULL);
    if(rc){int e=errno;reset_locked();return fail(e);}
    return 0;
}

int fc_spn_prepare(void)
{
    pthread_mutex_lock(&lock);
    int rc=start(), e=errno;
    pthread_mutex_unlock(&lock);
    errno=e;return rc;
}

int fc_submit_projection_spn(const char *name,const uint8_t *weight,const uint8_t *act,
                             unsigned blocks,unsigned rows,unsigned b,int64_t *out,struct fc_stats *s)
{
    if(!name||!weight||!act||!out||!s||!b||b>SPN_MAX_BATCH)return fail(EINVAL);
    unsigned i=0;
    while(i<SPN_MAX_TENSORS && strcmp(name,catalog[i].name))i++;
    if(i==SPN_MAX_TENSORS || rows!=catalog[i].rows || blocks!=catalog[i].blocks)return fail(EINVAL);
    unsigned raw=34*blocks*rows, act_bytes=((34*blocks+15)&~15u)*b, out_bytes=8*rows*b;
    pthread_mutex_lock(&lock);
    uint64_t t0=ns(), t1, t2;
    int rc=-1;
    if(start())goto done;
    if(cache[i].verified!=weight){
        if(digest_ok(weight,raw,catalog[i].digest))goto done;
        cache[i].verified=weight;
    }
    bool hit=cache[i].handle!=0;
    if(!hit && upload(i,weight,false))goto done;
    struct spn_submit j={.handle=cache[i].handle,.activation=(uintptr_t)act,.blocks=blocks,.rows=rows,.batch=b};
    t1=ns();
    if(device_ioctl(fd,SPN_SUBMIT,&j))goto done;
    t2=ns();
    if(j.flags || !j.cycles || j.act_bytes!=act_bytes || j.weight_bytes!=((raw+15)&~15u) ||
       j.out_bytes!=out_bytes || !j.responses || j.rows_done!=rows || j.emitted!=rows*b){
        errno=EPROTO;goto done;
    }
    ssize_t got=device_read(fd,scratch,out_bytes);
    if(got<0)goto done;
    if((unsigned)got!=out_bytes){errno=EPROTO;goto done;}
    memcpy(out,scratch,out_bytes);
    *s=(struct fc_stats){.cycles=j.cycles,.in_bytes=j.act_bytes+j.weight_bytes,.out_bytes=j.out_bytes,
        .b_responses=j.responses,.pack_ns=t1-t0,.ioctl_ns=ns()-t1,.return_ns=ns()-t2};
    fprintf(stderr,"FC_SPN_CMD seq=%llu tensor=%s hit=%u miss=%u resident=%u host_weight_bytes=%u act_bytes=%u weight_dma_bytes=%u output_bytes=%u\n",
            ++serial,name,hit,!hit,cache[i].resident,hit?0:raw,j.act_bytes,j.weight_bytes,j.out_bytes);
    rc=0;
done:
    {int e=errno;pthread_mutex_unlock(&lock);errno=e;}
    return rc;
}
