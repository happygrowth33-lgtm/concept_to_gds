// SPDX-License-Identifier: GPL-2.0-only
/* Userspace, memory-only. Compiles the driver's actual epoch state machine.
 * No device is opened, no physical addresses are returned and no RUN exists. */
#define _GNU_SOURCE
#include "../prj4_resident.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <linux/if_alg.h>
#include <sys/socket.h>

typedef uint32_t u32;
typedef uint64_t u64;
typedef uint8_t u8;
#define R_PER_LAYER 7U
#define R_LAYERS 18U
#define U64_MAX UINT64_MAX
#define WARN_ON(x) (x)
#define u64_to_user_ptr(x) ((void *)(uintptr_t)(x))
#define access_ok(p,n) ((p) && (n)>0)
#define cond_resched() ((void)0)
struct sha256_state { int socket; };
static void sha256_init(struct sha256_state *s)
{
    struct sockaddr_alg addr = {.salg_family=AF_ALG,.salg_type="hash",.salg_name="sha256"};
    int fd = socket(AF_ALG, SOCK_SEQPACKET, 0);
    assert(fd >= 0 && !bind(fd,(struct sockaddr *)&addr,sizeof(addr)));
    s->socket = accept(fd,NULL,NULL);
    assert(s->socket>=0);
    close(fd);
}
static void sha256_update(struct sha256_state *s,const void *ptr,size_t n)
{
    const uint8_t *buf = ptr;
    while (n) {
        size_t chunk=n<32768?n:32768;
        ssize_t done=send(s->socket,buf,chunk,MSG_MORE);
        assert(done>0);
        n-=(size_t)done; buf+=done;
    }
}
static void sha256_final(struct sha256_state *s,u8 *out)
{
    assert(send(s->socket,NULL,0,0)==0 && read(s->socket,out,32)==32);
    close(s->socket);
}
static int hex2bin(u8 *dst,const char *hex,size_t n)
{
    for (size_t i=0;i<n;i++) {
        char pair[3]={hex[2*i],hex[2*i+1],0},*end;
        unsigned long val=strtoul(pair,&end,16);
        if (*end || val>255) return -EINVAL;
        dst[i]=(uint8_t)val;
    }
    return 0;
}
struct prj4_mem { void *cpu; size_t bytes; u32 dma; };
struct prj4_residency {
    struct prj4_r_state state;
    struct prj4_mem ext[R_LAYERS][PRJ4_WORKERS];
    bool loaded[PRJ4_R_SLOTS], poisoned;
};
struct prj4_dev { struct prj4_residency r; uint64_t weight_copy_total; unsigned int ready,pending; struct prj4_mem mem[6]; int *reader; };
static int live_extents, fail_after=-1;
static int alloc_extent(struct prj4_dev *d,unsigned g,unsigned p,size_t n)
{
    struct prj4_mem *m=&d->r.ext[g][p];
    if (live_extents==fail_after) return -ENOMEM;
    m->cpu=malloc(n); if(!m->cpu)return -ENOMEM;
    m->bytes=n;m->dma=0x10000000+0x200000*(g*4+p);live_extents++;return 0;
}
static void free_extent(struct prj4_dev *d,struct prj4_mem *m)
{
    (void)d;
    if(m->cpu) { free(m->cpu); live_extents--; }
}
static uint64_t next_epoch(void) { static uint64_t n; return ++n; }
static size_t copy_from_user(void *dst,const void *src,size_t n) { memcpy(dst,src,n);return 0; }
#define __user
#include "../copy_weight.inc"
#include "../resident.inc"

static struct prj4_r_load descriptor(const uint8_t *gguf,struct prj4_dev *d,unsigned id)
{
    const struct prj4_slot *s=&catalog[id];
    return (struct prj4_r_load){.epoch=d->r.state.epoch,.slot=id,.rows=s->rows,
            .blocks=s->blocks,.gguf_offset=s->gguf_offset,.weight=(uintptr_t)(gguf+s->gguf_offset)};
}
int main(int argc,char **argv)
{
    if(argc!=2){fprintf(stderr,"usage: %s pinned-model.gguf\n",argv[0]);return 2;}
    int fd=open(argv[1],O_RDONLY|O_CLOEXEC);
    struct stat st;
    assert(fd>=0 && fstat(fd,&st)==0 && st.st_size>0);
    uint8_t *gguf=mmap(NULL,st.st_size,PROT_READ,MAP_PRIVATE,fd,0);
    assert(gguf!=MAP_FAILED);close(fd);
    struct prj4_dev d={0};
    size_t off,n,sum=0;
    fail_after=13;
    assert(begin_resident(&d)==-ENOMEM && !live_extents && !d.r.state.epoch);
    fail_after=-1;
    assert(begin_resident(&d)==0 && live_extents==72 && begin_resident(&d)==-EBUSY);
    u64 stale=d.r.state.epoch;
    assert(seal_resident(&d,stale)==-ENODATA);
    struct prj4_r_load l=descriptor(gguf,&d,0);
    l.rows++; assert(load_resident(&d,&l)==-EINVAL);
    l=descriptor(gguf,&d,0);l.gguf_offset++;assert(load_resident(&d,&l)==-EINVAL);
    l=descriptor(gguf,&d,0);l.slot=126;assert(load_resident(&d,&l)==-EINVAL);
    l=descriptor(gguf,&d,0);l.weight=UINT64_MAX-1;assert(load_resident(&d,&l)==-EFAULT);
    l=descriptor(gguf,&d,0);
    l.weight=(uintptr_t)(gguf+catalog[3].gguf_offset);
    assert(load_resident(&d,&l)==-EBADMSG && d.r.poisoned);
    assert(seal_resident(&d,stale)==-EPERM);
    release_resident(&d);assert(live_extents==0 && !d.r.state.epoch);
    assert(begin_resident(&d)==0 && stale!=d.r.state.epoch);
    l=descriptor(gguf,&d,0);
    size_t changed_bytes=(size_t)l.rows*l.blocks*34;
    uint8_t *changed=malloc(changed_bytes);
    assert(changed!=NULL);
    memcpy(changed,(void *)(uintptr_t)l.weight,changed_bytes);
    changed[changed_bytes-1]^=1;
    l.weight=(uintptr_t)changed;
    assert(load_resident(&d,&l)==-EBADMSG && !d.r.state.slots_loaded);
    free(changed);
    release_resident(&d);
    assert(begin_resident(&d)==0);
    l=descriptor(gguf,&d,0);
    l.epoch=stale;assert(load_resident(&d,&l)==-ESTALE);
    for(unsigned id=0;id<126;id++){
        const struct prj4_slot *s=&catalog[id];
        l=descriptor(gguf,&d,id);
        assert((uint64_t)s->gguf_offset+(uint64_t)s->rows*s->blocks*34<=(uint64_t)st.st_size);
        assert(load_resident(&d,&l)==0);
        assert(load_resident(&d,&l)==-EEXIST);
        for(unsigned p=0;p<4;p++){
            assert(slot_range(id,p,&off,&n)==0);
            struct prj4_mem *m=&d.r.ext[id/7][p];
            assert(off+n<=m->bytes);
            assert(!memcmp((uint8_t*)m->cpu+off,gguf+s->gguf_offset+p*n,n));
            sum+=n;
        }
        printf("{\"slot\":%u,\"name\":\"%s\",\"gguf_offset\":%u,\"rows\":%u,\"blocks\":%u,\"weight_sha256\":\"%s\"}\n",
               id,s->name,s->gguf_offset,s->rows,s->blocks,s->sha256);
    }
    assert(!seal_resident(&d,d.r.state.epoch));
    assert(load_resident(&d,&l)==-EPERM && seal_resident(&d,d.r.state.epoch)==-EPERM);
    assert(d.r.state.slots_loaded==126 && sum==PRJ4_R_BYTES &&
           d.r.state.load_weight_user_bytes==PRJ4_R_BYTES && d.r.state.warm_weight_user_bytes==0);
    d.pending=4;release_resident(&d);assert(live_extents==72);
    d.pending=0;release_resident(&d);assert(!live_extents && !d.r.state.sealed);
    munmap(gguf,st.st_size);
    puts("{\"memory_only\":true,\"verified_slices\":504,\"loaded_bytes\":106536960,\"hardware_submits\":0}");
    return 0;
}
