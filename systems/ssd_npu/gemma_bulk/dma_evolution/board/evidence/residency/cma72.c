// Reserve the actual page-rounded bank topology concurrently. CPU-only, no DMA device commands.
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
#include <unistd.h>
enum {N=81,PAGE=4096};
int main(void) {
    int fd[N]; size_t bytes[N]; void *map[N];
    int h=open("/dev/dma_heap/reserved",O_RDWR|O_CLOEXEC);
    if(h<0 || sysconf(_SC_PAGESIZE)!=PAGE) return 2;
    size_t total=0; unsigned accepted=0;
    setvbuf(stdout,NULL,_IOLBF,0);
    for(unsigned i=0;i<N;i++){
        size_t n=i==0?176UL<<20:i<=72?1482752:i==73?64UL<<20:i==74?262144:i==75?4096:i==76?32768:2228224;
        struct dma_heap_allocation_data a={.len=n,.fd_flags=O_RDWR|O_CLOEXEC};
        if(ioctl(h,DMA_HEAP_IOCTL_ALLOC,&a)) {printf("reject slot=%u bytes=%zu errno=%d\n",i,n,errno);break;}
        fd[i]=a.fd; bytes[i]=n;
        map[i]=mmap(NULL,n,PROT_READ|PROT_WRITE,MAP_SHARED,a.fd,0);
        if(map[i]==MAP_FAILED){perror("mmap");return 2;}
        struct dma_buf_sync x={.flags=DMA_BUF_SYNC_START|DMA_BUF_SYNC_RW};
        if(ioctl(fd[i],DMA_BUF_IOCTL_SYNC,&x))return 3;
        volatile unsigned char *p=map[i];
        for(size_t k=0;k<n;k+=PAGE)p[k]=(unsigned char)(i+k/PAGE);
        for(size_t k=0;k<n;k+=PAGE)if(p[k]!=(unsigned char)(i+k/PAGE))return 3;
        x.flags=DMA_BUF_SYNC_END|DMA_BUF_SYNC_RW;if(ioctl(fd[i],DMA_BUF_IOCTL_SYNC,&x))return 3;
        accepted++;total+=n;
    }
    printf("accepted=%u requested=%d concurrent_bytes=%zu touched_and_checked=1 all_held=%d\n",accepted,N,total,accepted==N);
    for(unsigned i=0;i<accepted;i++){munmap(map[i],bytes[i]);close(fd[i]);}
    close(h);
    return accepted==N&&total==367628288 ? 0:4;
}
