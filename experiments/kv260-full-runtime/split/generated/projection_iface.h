#ifndef FC_PROJECTION_IFACE_H
#define FC_PROJECTION_IFACE_H
#include <stdint.h>
/* Native packed Q8_0: contiguous [token][K/32][34], weights [row][K/32][34].
 * Kernel returns compact little-endian int64 Q24.40 [row][B]. */
struct fc_stats { uint32_t flags,cycles,in_bytes,out_bytes,b_responses; uint64_t pack_ns,ioctl_ns,return_ns; };
typedef int (*fc_submit_fn)(const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
#endif
