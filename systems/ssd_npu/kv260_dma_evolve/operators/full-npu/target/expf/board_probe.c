// Board check, CPU only, no FPGA: does this machine's libm expf equal the model
// for every float32 in [-104, -0]? Build and run on the KV260:
//   cc -O2 -ffp-contract=off -o board_probe board_probe.c -lm && ./board_probe
// Expected on glibc 2.27 or later: "differences":0. Takes a few minutes on an A53.
#include <stdio.h>
#include <gnu/libc-version.h>
#include "expf_model.h"
int main(void) {
    unsigned long long n = 0, bad = 0;
    uint32_t first = 0;
    for (uint32_t u = 0x80000000u; u <= 0xC2D00000u; ++u) {
        float x; memcpy(&x, &u, 4);
        if (expf_bits(expf(x)) != expf_bits(expf_model(x, 0))) { if (!bad) first = u; bad++; }
        n++;
    }
    printf("{\"glibc\":\"%s\",\"inputs\":%llu,\"differences\":%llu,\"first_differing_input_bits\":\"0x%08x\"}\n",
           gnu_get_libc_version(), n, bad, first);
    return bad != 0;
}
