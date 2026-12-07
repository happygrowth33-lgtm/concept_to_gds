// Exhaustive comparison over every float32 in [-104, -0]: fused against
// unfused model, and each against double exp() rounded once to float.
#include <stdio.h>
#include "expf_model.h"
int main(void) {
    uint64_t n = 0, variants_differ = 0, unfused_vs_exp = 0, fused_vs_exp = 0, host_vs_unfused = 0;
    uint32_t first_diff = 0;
    for (uint32_t u = 0x80000000u; u <= 0xC2D00000u; ++u) {
        float x; memcpy(&x, &u, 4);
        const float a = expf_model(x, 0), b = expf_model(x, 1), ref = (float)exp((double)x), host = expf(x);
        n++;
        if (expf_bits(a) != expf_bits(b)) { if (!variants_differ) first_diff = u; variants_differ++; }
        unfused_vs_exp += expf_bits(a) != expf_bits(ref);
        fused_vs_exp += expf_bits(b) != expf_bits(ref);
        host_vs_unfused += expf_bits(host) != expf_bits(a);
    }
    printf("{\"inputs\":%llu,\"fused_differs_from_unfused\":%llu,\"first_differing_input_bits\":\"0x%08x\","
           "\"unfused_differs_from_rounded_double_exp\":%llu,\"fused_differs_from_rounded_double_exp\":%llu,"
           "\"this_host_expf_differs_from_unfused_model\":%llu}\n",
           (unsigned long long)n, (unsigned long long)variants_differ, first_diff,
           (unsigned long long)unfused_vs_exp, (unsigned long long)fused_vs_exp, (unsigned long long)host_vs_unfused);
    return 0;
}
