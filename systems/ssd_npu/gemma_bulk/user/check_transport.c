/* Two bounded positive DMA reads exercise both HP ports before any large sweep. */
#define _POSIX_C_SOURCE 200809L
#include "../driver/khb.h"
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

int main(void) {
    const unsigned lane=4096, total=2*lane;
    int fd=open(KHB_DEVICE,O_RDWR|O_CLOEXEC);
    struct khb_info info={0};
    if(fd<0 || ioctl(fd,KHB_GET_INFO,&info) || info.buffer_bytes<total) return 1;
    uint32_t *p=mmap(NULL,info.buffer_bytes,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    if(p==MAP_FAILED) return 1;
    uint32_t expected[2]={0,0}, state=0x6b1d2f20;
    for(unsigned i=0;i<total/4;++i){
        state^=state<<13;state^=state>>17;state^=state<<5;
        p[i]=state;expected[i/(lane/4)]^=state;
    }
    if(!expected[0] || !expected[1] || expected[0]==expected[1]) return 1;
    for(unsigned mode=0;mode<2;++mode){
        struct khb_run r={.mode=mode};
        r.length[0]=mode?lane:total;
        r.offset[1]=mode?lane:0;
        r.length[1]=mode?lane:0;
        if(ioctl(fd,KHB_RUN,&r) || (r.status&7)!=2 || !r.cycles || !r.wall_ns ||
            r.bytes[0]!=r.length[0] || r.bytes[1]!=r.length[1] ||
            r.checksum[0]!=(mode?expected[0]:(expected[0]^expected[1])) ||
            r.checksum[1]!=(mode?expected[1]:0)) {
            perror("physical HP smoke");return 1;
        }
        printf("{\"mode\":%u,\"bytes0\":%u,\"bytes1\":%u,\"xor0\":%u,\"xor1\":%u,"
               "\"cycles\":%u,\"driver_ns\":%llu}\n",mode,r.bytes[0],r.bytes[1],
               r.checksum[0],r.checksum[1],r.cycles,(unsigned long long)r.wall_ns);
    }
    munmap(p,info.buffer_bytes);
    close(fd);
    return 0;
}
