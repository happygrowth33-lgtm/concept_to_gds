// Anonymous, temporary, CPU-only measurement. Never open fabric or physical memory.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
enum { PORTS=4, MIB=1<<20, SHARD=26634240, PAGE=4096 };
struct extent { const char *role; size_t size; int fd; unsigned char *p; };
static uint64_t ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC_RAW,&t)) exit(2);
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}
static void syncbuf(int fd, uint64_t flags) {
    struct dma_buf_sync s={.flags=flags};
    int rc;
    do { rc=ioctl(fd,DMA_BUF_IOCTL_SYNC,&s); } while(rc<0 && errno==EINTR);
    if(rc<0){perror("DMA_BUF_IOCTL_SYNC");exit(2);}
}
static void memory(const char *phase) {
    FILE *f=fopen("/proc/meminfo","r"); char line[256];
    if(!f) exit(2);
    while(fgets(line,sizeof line,f)) {
        if(!strncmp(line,"CmaFree:",8)||!strncmp(line,"CmaTotal:",9)||!strncmp(line,"MemAvailable:",13))
            printf("memory %s %s",phase,line);
    }
    fclose(f);
}
int main(void) {
    setvbuf(stdout,NULL,_IOLBF,0);
    struct extent e[]={
        {"head",176*MIB,-1,0},{"body0",SHARD,-1,0},{"body1",SHARD,-1,0},
        {"body2",SHARD,-1,0},{"body3",SHARD,-1,0},{"fifth_input",64*MIB,-1,0},
        {"fifth_output",8*4096*8,-1,0},{"body_activation",34*64,-1,0},{"body_output",4096*8,-1,0},
        {"legacy_stage0",1024*34*64,-1,0},{"legacy_stage1",1024*34*64,-1,0},
        {"legacy_stage2",1024*34*64,-1,0},{"legacy_stage3",1024*34*64,-1,0}
    };
    const unsigned n=sizeof(e)/sizeof(e[0]);
    if(sysconf(_SC_PAGESIZE)!=PAGE) return 2;
    int heap=open("/dev/dma_heap/reserved",O_RDWR|O_CLOEXEC);
    if(heap<0){perror("open reserved heap");return 2;}
    memory("before");
    size_t total=0;
    unsigned successes=0;
    for(unsigned i=0;i<n;i++) {
        size_t aligned=(e[i].size+PAGE-1)&~(size_t)(PAGE-1);
        struct dma_heap_allocation_data alloc={.len=aligned,.fd_flags=O_RDWR|O_CLOEXEC};
        uint64_t begin=ns();
        if(ioctl(heap,DMA_HEAP_IOCTL_ALLOC,&alloc)<0) {
            printf("allocate role=%s bytes=%zu errno=%d success=0\n",e[i].role,aligned,errno); break;
        }
        e[i].fd=alloc.fd; total+=aligned; successes++;
        e[i].p=mmap(NULL,aligned,PROT_READ|PROT_WRITE,MAP_SHARED,e[i].fd,0);
        if(e[i].p==MAP_FAILED){perror("mmap returned heap allocation");return 2;}
        syncbuf(e[i].fd,DMA_BUF_SYNC_START|DMA_BUF_SYNC_RW);
        for(size_t j=0;j<aligned;j+=PAGE) e[i].p[j]=(unsigned char)(i+1);
        for(size_t j=0;j<aligned;j+=PAGE) {if(e[i].p[j]!=(unsigned char)(i+1))return 3;}
        syncbuf(e[i].fd,DMA_BUF_SYNC_END|DMA_BUF_SYNC_RW);
        printf("allocate role=%s bytes=%zu allocation_init_ns=%"PRIu64" success=1\n",e[i].role,aligned,ns()-begin);
    }
    close(heap); memory("all_held");
    printf("plan regions=%u allocated=%u concurrent_bytes=%zu\n",n,successes,total);
    if(successes==n) {
        size_t body=(size_t)PORTS*SHARD;
        unsigned char *src=malloc(body),*ordinary=malloc(body);
        if(!src||!ordinary)return 2;
        for(size_t k=0;k<body;k++) src[k]=(unsigned char)(k^(k>>17));
        memset(ordinary,0,body);
        for(unsigned round=0;round<16;round++) {
            for(unsigned pass=0;pass<2;pass++){
                int dma=(pass+round)%2;
                uint64_t begin=ns(),copy=0;
                for(unsigned j=0;j<PORTS;j++){
                    struct extent *sh=&e[1+j];
                    if(dma)syncbuf(sh->fd,DMA_BUF_SYNC_START|DMA_BUF_SYNC_WRITE);
                    uint64_t t=ns();
                    memcpy(dma?sh->p:ordinary+j*SHARD,src+j*SHARD,SHARD);
                    copy+=ns()-t;
                    if(dma)syncbuf(sh->fd,DMA_BUF_SYNC_END|DMA_BUF_SYNC_WRITE);
                }
                printf("copy traversal=%u dest=%s bytes=%zu copy_ns=%"PRIu64" with_sync_ns=%"PRIu64"\n",round+1,dma?"cma_dmabuf":"ordinary",body,copy,ns()-begin);
            }
        }
        int good=memcmp(src,ordinary,body)==0;
        for(unsigned j=0;j<PORTS;j++){
            syncbuf(e[1+j].fd,DMA_BUF_SYNC_START|DMA_BUF_SYNC_READ);
            good&=memcmp(e[1+j].p,src+j*SHARD,SHARD)==0;
            syncbuf(e[1+j].fd,DMA_BUF_SYNC_END|DMA_BUF_SYNC_READ);
        }
        printf("all_bytes_verified=%d\n",good);
        if(!good)return 3;
        free(src);free(ordinary);
    }
    for(unsigned i=0;i<successes;i++){munmap(e[i].p,e[i].size);close(e[i].fd);}
    memory("released");
    return successes==n?0:4;
}
