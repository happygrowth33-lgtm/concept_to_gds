#ifndef GEMMA_ROPE_TABLE_H
#define GEMMA_ROPE_TABLE_H
#include <math.h>
// The same pair applies to Q and K and is reused across layers of one type.
// Compile without fast-math or FMA contraction, using the pinned host libm.
static inline void gemma_rope_coeff(float c[128], float s[128], int position,
                                    float base, float scale) {
    const float step=powf(base,-2.0f/256.0f);
    float theta=(float)position;
    for (int i=0;i<128;++i) {
        const float angle=theta*scale;
        c[i]=cosf(angle);
        s[i]=sinf(angle);
        theta*=step;
    }
}
#endif
