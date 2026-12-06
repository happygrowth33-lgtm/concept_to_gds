#define _POSIX_C_SOURCE 200809L
#include "../driver/khb.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

enum { BLOCKS = 20, PAYLOAD = BLOCKS * 64 };
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static int fd = -1;
static uint8_t *buffer;
static size_t map_size;
struct counts { uint64_t calls, bytes, blocks, cycles, ioctl_ns; };
static struct counts phase_totals[3];
static const char *phases[] = {"warmup", "prefill", "decode"};

static int phase_index(void) {
    const char *phase = getenv("KHC_PHASE");
    for (int i = 0; i < 3; ++i)
        if (phase && strcmp(phase, phases[i]) == 0) return i;
    return -1;
}

static int open_device(void) {
    if (buffer) return 0;
    struct khb_info info = {0};
    fd = open(KHB_DEVICE, O_RDWR | O_CLOEXEC);
    if (fd < 0) return -1;
    if (ioctl(fd, KHB_GET_INFO, &info) != 0) goto error;
    if (info.abi_version != KHB_ABI_VERSION || info.device_id != KHC_DEVICE_ID ||
        (info.features & 3) != 3 || info.buffer_bytes < PAYLOAD) { errno=ENODEV; goto error; }
    map_size = info.buffer_bytes;
    void *region = mmap(NULL, map_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (region == MAP_FAILED) goto error;
    buffer = region;
    return 0;
error: {
    int saved=errno;
    close(fd); fd=-1; errno=saved;
    return -1;
}}

int khc_dot_raw(const void *weight_q8, const void *activation_q8, int32_t partial[80]) {
    if (!weight_q8 || !activation_q8 || !partial) { errno=EINVAL; return -1; }
    const int phase = phase_index();
    if (phase < 0) { errno=EINVAL; return -1; }
    uint8_t packet[PAYLOAD];
    const uint8_t *w=weight_q8, *a=activation_q8;
    for (size_t b=0; b<BLOCKS; ++b) {
        memcpy(packet+64*b,    w+34*b+2,32);
        memcpy(packet+64*b+32, a+34*b+2,32);
    }
    uint32_t expected=0;
    for (size_t i=0; i<PAYLOAD; i+=4)
        expected^=(uint32_t)packet[i] | ((uint32_t)packet[i+1]<<8) |
                  ((uint32_t)packet[i+2]<<16) | ((uint32_t)packet[i+3]<<24);
    struct khc_dot result={0};
    pthread_mutex_lock(&lock);
    int rc=open_device();
    if (rc==0) {
        memcpy(buffer,packet,sizeof(packet));
        rc=ioctl(fd,KHC_DOT,&result);
    }
    if (rc==0 && (result.blocks!=BLOCKS || result.bytes!=PAYLOAD || result.cycles==0 ||
                  (result.status&7)!=2 || result.checksum!=expected)) { errno=EIO; rc=-1; }
    if (rc==0) {
        memcpy(partial,result.partial,sizeof(result.partial));
        struct counts *p=&phase_totals[phase];
        p->calls++; p->bytes+=result.bytes; p->blocks+=result.blocks;
        p->cycles+=result.cycles; p->ioctl_ns+=result.wall_ns;
    } else {
        fprintf(stderr,"KHC_DMA_ERROR phase=%s errno=%d status=%u blocks=%u bytes=%u\n",
                phases[phase],errno,result.status,result.blocks,result.bytes);
    }
    pthread_mutex_unlock(&lock);
    return rc;
}

__attribute__((destructor)) static void finish(void) {
    if (!buffer) return;
    for(int i=0;i<3;++i) {
        const struct counts *p=&phase_totals[i];
        fprintf(stderr,"KHC_DMA phase=%s calls=%"PRIu64" bytes=%"PRIu64" blocks=%"PRIu64
                " cycles=%"PRIu64" ioctl_ns=%"PRIu64"\n",
                phases[i],p->calls,p->bytes,p->blocks,p->cycles,p->ioctl_ns);
    }
    munmap(buffer,map_size);
    close(fd);
}
