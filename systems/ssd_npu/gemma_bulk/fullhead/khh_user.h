#ifndef KHH_USER_H
#define KHH_USER_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
struct khh_reply {
    uint32_t id[8];              /* bank 0 ranks 0..3, then bank 1 ranks 0..3 */
    int64_t score_q40[8];        /* same global candidates, signed Q*.40 */
    uint32_t top_valid[2];       /* unshifted four-bit masks */
    uint32_t flags[2];
    uint32_t rows_done[2];
    uint32_t beats_in[2];
};
int khh_head_raw(const void *weights_q8, uint32_t rows, uint32_t k,
                 const void *activation_q8, struct khh_reply *reply);
#ifdef __cplusplus
}
#endif
#endif
