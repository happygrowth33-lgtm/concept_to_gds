/* SPDX-License-Identifier: MIT */
#ifndef PFL1_USER_H
#define PFL1_USER_H
#include <stdint.h>
#include "pfl1.h"
#ifdef __cplusplus
extern "C" {
#endif

struct pfl1_context {
    int fd;
    uint8_t *buffer; /* coherent mmap covering info.buffer_bytes */
    struct pfl1_info info;
};
int pfl1_open(struct pfl1_context *ctx);
void pfl1_close(struct pfl1_context *ctx);
/* Fill descriptor and set result_ptr/capacity for compact [row_count,token_count]
 * signed int64 Q40 output. Set both counts and pointer/capacity zero for timing
 * only. Returns 0 on success, -1 + errno otherwise; stats copied on terminal
 * transport/numeric errors. Process must exclusively own and synchronize ctx. */
int pfl1_run(struct pfl1_context *ctx, struct pfl1_run *run);
#ifdef __cplusplus
}
#endif
#endif
