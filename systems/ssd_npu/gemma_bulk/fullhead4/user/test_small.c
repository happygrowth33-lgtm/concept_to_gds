/* Offline physical-CLI test with independent FP32 dot and stable insertion sort. */
#define _GNU_SOURCE
#include "khh2.h"
#include "../../driver/khb.h"
#include <assert.h>
#include <errno.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

static uint8_t *mapping;
int __wrap_open(const char *path, int flags, ...) {
    (void) flags;
    assert(!strcmp(path,KHB_DEVICE));
    return 19;
}
int __wrap_close(int fd) { assert(fd==19); return 0; }
void *__real_mmap(void *, size_t, int, int, int, off_t);
void *__wrap_mmap(void *address, size_t n, int prot, int flags, int fd, off_t offset) {
    assert(fd==19 && !address && !offset && flags==MAP_SHARED);
    mapping = __real_mmap(NULL,n,prot,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    return mapping;
}
static float scale(const uint8_t *p) {
    int bits = p[0]+256*p[1];
    return ldexpf(bits&32768?-1.0f:1.0f,((bits>>10)&31)-15);
}
int __wrap_ioctl(int fd, unsigned long op, ...) {
    assert(fd==19);
    va_list ap;
    va_start(ap,op);
    if (op==KHB_GET_INFO) {
        struct khb_info *i=va_arg(ap,struct khb_info *);
        *i=(struct khb_info){KHB_ABI_VERSION, 32768, KHH2_DEVICE_ID, KHH2_FEATURES};
        va_end(ap); return 0;
    }
    assert(op==KHH2_HEAD);
    struct khh2_head *h=va_arg(ap,struct khh2_head *); va_end(ap);
    unsigned len=688+h->rows*680;
    h->status=2;h->cycles=len/16+4;h->wall_ns=12000;
    for (unsigned p=0;p<4;p++) {
        const uint8_t *s=mapping+h->offset[p];
        struct khh2_lane *l=&h->lane[p];
        l->rows=h->rows;l->beats=len/16;h->bytes[p]=len;
        for (unsigned j=0;j<len;j++) h->byte_xor[p]^=(uint32_t)s[j]<<(8*(j%4));
        for (unsigned r=0;r<h->rows;r++) {
            const uint8_t *w=s+688+r*680;
            float total=0;
            for (unsigned k=0;k<640;k++) {
                unsigned b=k/32,j=k%32;
                float a=scale(s+b*34)*(float)(int8_t)s[b*34+2+j];
                float weight=scale(w+b*34)*(float)(int8_t)w[b*34+2+j];
                total += a*weight;
            }
            int64_t q=(int64_t)(total*0x1p40f);
            l->checksum+=(uint64_t)q;
            unsigned pos=0;
            while (pos<4 && (l->valid_mask & (1U<<pos)) && l->score[pos]>=q) pos++;
            if (pos<4) {
                for(unsigned k=3;k>pos;k--){l->score[k]=l->score[k-1];l->id[k]=l->id[k-1];}
                l->score[pos]=q;l->id[pos]=p*h->rows+r;
                l->valid_mask=((l->valid_mask<<1)|1)&15;
            }
        }
    }
    const char *fault=getenv("KHH2_INJECT");
    if (!fault) return 0;
    if (!strcmp(fault,"score3")) h->lane[3].score[0]++;
    else if (!strcmp(fault,"checksum2")) h->lane[2].checksum++;
    else if (!strcmp(fault,"bytes3")) h->bytes[3]-=16;
    else if (!strcmp(fault,"beats2")) h->lane[2].beats--;
    else if (!strcmp(fault,"xor3")) h->byte_xor[3]^=1;
    else if (!strcmp(fault,"flags2")) h->lane[2].flags=1;
    else if (!strcmp(fault,"tie3")) {
        unsigned tmp=h->lane[3].id[0];h->lane[3].id[0]=h->lane[3].id[1];h->lane[3].id[1]=tmp;
    } else abort();
    return 0;
}
