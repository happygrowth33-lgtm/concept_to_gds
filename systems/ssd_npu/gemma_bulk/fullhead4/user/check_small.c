/* Physical KHH2 qualification. Build: cc -O2 -std=c11 -Wall -Wextra -Werror check_small.c -o check_small
 * This uses four disjoint row slices, with distinguishable HP2/HP3 content.
 * All fixture scales are signed powers of two in [2^-11,2^-9] in magnitude.
 * At a common denominator 2^22 every absolute product sum is below 2^24.
 * Thus A53 fp32 multiplication, association and addition are exact on these fixtures,
 * and conversion to tile Q40 requires no rounding. Real Gemma inputs need certification.
 */
#define _POSIX_C_SOURCE 200809L
#include "../../driver/khb.h"
#include "khh2.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

enum { R = 8, BLOCKS = 20, Q = 32, BLOCK_BYTES = 34, PORTS = KHH2_PORTS,
       SPAN = KHH2_HEADER_BYTES + R * KHH2_ROW_BYTES, TOTAL = PORTS * SPAN };
_Static_assert(SPAN % 16 == 0 && BLOCKS * BLOCK_BYTES == KHH2_ROW_BYTES, "stream geometry");

struct ranked { uint32_t id; int64_t value; };
struct expected {
    struct ranked rank[R];
    uint64_t sum;
    uint32_t word_xor;
};

static int compare(const void *left, const void *right)
{
    const struct ranked *a = left, *b = right;
    if (a->value != b->value) return a->value > b->value ? -1 : 1;
    return (a->id > b->id) - (a->id < b->id);
}

static void set_scale(uint8_t *p, unsigned exp, bool negative)
{
    uint16_t bits = (uint16_t)((exp << 10) | (negative ? 0x8000 : 0));
    p[0] = (uint8_t)bits; p[1] = (uint8_t)(bits >> 8);
}

/* Signed, finite fp16 coefficient in units of 2^-11; intentionally fixture-specific. */
static int scale_units(const uint8_t *p)
{
    uint16_t h = (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
    unsigned exp = (h >> 10) & 31;
    if ((h & 1023) || exp < 4 || exp > 6) abort();
    int magnitude = 1 << (exp - 4);
    return (h & 0x8000) ? -magnitude : magnitude;
}

static int s8(uint8_t b) { return b < 128 ? (int)b : (int)b - 256; }

static int64_t score(const uint8_t *act, const uint8_t *weight)
{
    int64_t units = 0;
    for (unsigned b = 0; b < BLOCKS; ++b, act += BLOCK_BYTES, weight += BLOCK_BYTES) {
        int dot = 0;
        for (unsigned i = 0; i < Q; ++i)
            dot += s8(act[2+i]) * s8(weight[2+i]);
        units += (int64_t)dot * scale_units(act) * scale_units(weight);
    }
    return units * (INT64_C(1) << 18);
}

static void prepare(unsigned which, uint8_t streams[PORTS][SPAN], struct expected gold[PORTS])
{
    /* First case has a highest-score tie across HP2 and HP3. Second case has
       exclusively negative scores, tied leaders, and a different winning ID. */
    static const int coefficient[2][PORTS*R] = {
        {-5,3,7,-4,7,2,6,0, 4,-6,7,7,2,1,6,-2,
         3,9,0,4,-2,9,2,1, -3,8,9,4,9,8,2,-1},
        {-7,-2,-4,-3,-2,-8,-6,-9, -5,-3,-8,-3,-7,-3,-5,-4,
         -8,-4,-3,-2,-1,-7,-2,-4, -1,-6,-4,-5,-1,-8,-2,-6}
    };
    memset(streams, 0, TOTAL);
    memset(gold, 0, sizeof(*gold) * PORTS);
    for (unsigned lane = 0; lane < PORTS; ++lane) {
        uint8_t *s = streams[lane];
        for (unsigned b = 0; b < BLOCKS; ++b) {
            uint8_t *a = s + b * BLOCK_BYTES;
            bool a_neg = (b + which) % 5 == 0;
            bool w_neg = (b + 3*which) % 7 == 1;
            set_scale(a, 4 + (b + which) % 3, a_neg);
            for (unsigned i = 0; i < Q; ++i) {
                int v = (int)((17*i + 7*b + 3*which + (i >> 2)) % 11) - 5;
                a[2+i] = (uint8_t)v;
            }
            for (unsigned row = 0; row < R; ++row) {
                uint8_t *w = s + KHH2_HEADER_BYTES + row*KHH2_ROW_BYTES + b*BLOCK_BYTES;
                set_scale(w, 4 + (2*b + 1 + which) % 3, w_neg);
                for (unsigned i = 0; i < Q; ++i) {
                    int v = coefficient[which][lane*R+row] * s8(a[2+i]);
                    w[2+i] = (uint8_t)((a_neg != w_neg) ? -v : v);
                }
            }
        }
        for (unsigned i = 0; i < SPAN; i += 4)
            gold[lane].word_xor ^= (uint32_t)s[i] | (uint32_t)s[i+1]<<8 |
                                   (uint32_t)s[i+2]<<16 | (uint32_t)s[i+3]<<24;
        for (unsigned row = 0; row < R; ++row) {
            int64_t v = score(s, s + KHH2_HEADER_BYTES + row*KHH2_ROW_BYTES);
            gold[lane].rank[row] = (struct ranked){lane*R+row, v};
            gold[lane].sum += (uint64_t)v;
        }
        qsort(gold[lane].rank, R, sizeof(struct ranked), compare);
    }
}

static int check_one(int fd, uint8_t *coherent, unsigned which)
{
    uint8_t streams[PORTS][SPAN];
    struct expected gold[PORTS];
    prepare(which, streams, gold);
    for (unsigned p = 1; p < PORTS; ++p)
        for (unsigned k = 0; k < p; ++k)
            if (gold[k].word_xor == gold[p].word_xor || gold[k].sum == gold[p].sum)
                abort(); /* Each port has a distinguishable data and score signature. */
    memcpy(coherent, streams, TOTAL);
    struct khh2_head c = {.rows=R, .offset={0, SPAN, 2*SPAN, 3*SPAN}};
    int rc = ioctl(fd, KHH2_HEAD, &c);
    int error = rc < 0 ? errno : 0;
    bool ok = !rc && c.rows == R && !c.reserved &&
              c.status == 2 && c.cycles >= SPAN / 16 && c.wall_ns > 0;
    printf("{\"case\":%u,\"ioctl_errno\":%d,\"status\":%u,\"cycles\":%u,\"rows_per_port\":%u,"
           "\"driver_wall_ns\":%" PRIu64 ",\"ports\":[",which,error,c.status,c.cycles,c.rows,(uint64_t)c.wall_ns);
    struct ranked shortlist[PORTS*4], all[PORTS*R];
    for (unsigned l = 0; l < PORTS; ++l) {
        const struct khh2_lane *r = &c.lane[l];
        bool valid = c.offset[l] == l*SPAN && c.bytes[l] == SPAN && c.byte_xor[l] == gold[l].word_xor &&
                     r->rows == R && r->beats == SPAN/16 && r->valid_mask == 15 && !r->flags &&
                     r->checksum == gold[l].sum;
        printf("%s{\"bytes\":%u,\"rows\":%u,\"beats\":%u,\"flags\":%u,\"mask\":%u,"
               "\"xor\":%u,\"expected_xor\":%u,\"sum_mod64\":\"%016" PRIx64
               "\",\"expected_sum_mod64\":\"%016" PRIx64 "\",\"top\":[",l?",":"",
               c.bytes[l],r->rows,r->beats,r->flags,r->valid_mask,c.byte_xor[l],gold[l].word_xor,
               (uint64_t)r->checksum,gold[l].sum);
        for (unsigned k = 0; k < 4; ++k) {
            shortlist[4*l+k] = (struct ranked){r->id[k], r->score[k]};
            valid = valid && r->id[k] == gold[l].rank[k].id && r->score[k] == gold[l].rank[k].value;
            printf("%s[%u,%" PRId64 "]",k?",":"",r->id[k],(int64_t)r->score[k]);
        }
        printf("],\"match\":%s}",valid?"true":"false");
        memcpy(all+l*R,gold[l].rank,R*sizeof(*all));
        ok = ok && valid;
    }
    qsort(all,PORTS*R,sizeof(*all),compare);
    qsort(shortlist,PORTS*4,sizeof(*shortlist),compare);
    for (unsigned k=0;k<4;k++)
        ok = ok && all[k].id == shortlist[k].id && all[k].value == shortlist[k].value;
    printf("],\"top_ids\":[%u,%u,%u,%u],\"expected_top_ids\":[%u,%u,%u,%u],\"pass\":%s}\n",
           shortlist[0].id,shortlist[1].id,shortlist[2].id,shortlist[3].id,
           all[0].id,all[1].id,all[2].id,all[3].id,ok?"true":"false");
    return ok ? 0 : 1;
}

int main(void)
{
    int fd = open(KHB_DEVICE, O_RDWR | O_CLOEXEC);
    if (fd < 0) { perror(KHB_DEVICE); return 1; }
    struct khb_info info = {0};
    if (ioctl(fd,KHB_GET_INFO,&info) < 0) { perror("KHB_GET_INFO"); close(fd); return 1; }
    if (info.abi_version != KHB_ABI_VERSION || info.device_id != KHH2_DEVICE_ID ||
        info.features != KHH2_FEATURES || info.buffer_bytes < TOTAL) {
        fprintf(stderr,"KHH2 image, feature bitmap or allocation mismatch\n"); close(fd); return 1;
    }
    uint8_t *mem = mmap(NULL,info.buffer_bytes,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    if (mem == MAP_FAILED) { perror("mmap"); close(fd); return 1; }
    int result = check_one(fd,mem,0);
    if (!result) result = check_one(fd,mem,1);
    if (munmap(mem,info.buffer_bytes)) { perror("munmap"); result = 1; }
    if (close(fd)) { perror("close"); result = 1; }
    return result;
}
