#ifndef KHH2_USER_H
#define KHH2_USER_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum { KHH2_REPLY_PORTS = 4, KHH2_REPLY_RANKS = 4, KHH2_REPLY_PER_PORT = 65536,
       KHH2_REPLY_BEATS = (688 + 680 * KHH2_REPLY_PER_PORT) / 16 };
struct khh2_reply {
    uint32_t id[KHH2_REPLY_PORTS*KHH2_REPLY_RANKS];
    int64_t score_q40[KHH2_REPLY_PORTS*KHH2_REPLY_RANKS];
    uint32_t top_valid[KHH2_REPLY_PORTS], flags[KHH2_REPLY_PORTS];
    uint32_t rows_done[KHH2_REPLY_PORTS], beats_in[KHH2_REPLY_PORTS];
};
int khh2_head_raw(const void *weights_q8, uint32_t rows, uint32_t k,
                  const void *activation_q8, struct khh2_reply *reply);
#ifdef __cplusplus
}
#endif
#endif
