// Independent arithmetic replay of the pinned armv8-a CPU flash kernel.
// One query head, one contiguous span of causal and unmasked K/V entries.
// Q is post-RoPE binary32, K/V are exact binary16 values widened to binary32.
#include <math.h>
#include <stddef.h>
#include <stdint.h>

static float half_store(float x) {
    return (float)(_Float16)x;
}

static float arm_dot(const float *scaled_query, const float *key) {
    // Four groups of four FP32 NEON lanes accumulate every 16th product.
    float acc[4][4] = {{0}};
    for (int block = 0; block < 256; block += 16) {
        for (int vec = 0; vec < 4; ++vec) {
            for (int lane = 0; lane < 4; ++lane) {
                int i = block + 4 * vec + lane;
                acc[vec][lane] = fmaf(key[i], scaled_query[i], acc[vec][lane]);
            }
        }
    }
    float lane[4];
    for (int j = 0; j < 4; ++j)
        lane[j] = (acc[0][j] + acc[2][j]) + (acc[1][j] + acc[3][j]);
    return (lane[0] + lane[1]) + (lane[2] + lane[3]);
}

void native_compat(const float *q, const float *k, const float *v, int n, float *out) {
    float scaled_query[256];
    for (int j = 0; j < 256; ++j)
        scaled_query[j] = half_store(q[j] * 0.0625f);
    float mass = 0.0f, maximum = -INFINITY;
    float acc[256] = {0};
    for (int t = 0; t < n; ++t) {
        float score = arm_dot(scaled_query, k + 256*t);
        float old_weight = 1.0f, new_weight = 1.0f;
        if (score > maximum) {
            old_weight = expf(maximum - score);
            maximum = score;
            for (int j = 0; j < 256; ++j)
                acc[j] = half_store(acc[j] * old_weight);
        } else {
            new_weight = expf(score - maximum);
        }
        for (int j = 0; j < 256; ++j)
            acc[j] = half_store(fmaf(v[256*t+j], new_weight, acc[j]));
        mass = mass * old_weight + new_weight;
    }
    float inverse = 1.0f / mass;
    for (int j = 0; j < 256; ++j)
        out[j] = acc[j] * inverse;
}
