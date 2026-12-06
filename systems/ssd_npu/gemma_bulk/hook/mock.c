// ARM VM qualification only: this library performs no device I/O.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
__attribute__((constructor)) static void mock_identify(void) {
    fprintf(stderr, "KHC1_MOCK_SOFTWARE_ONLY\n");
}
int khc_dot_raw(const void *vw, const void *va, int32_t partial[80]) {
    const int8_t *w = vw, *a = va;
    for (int b = 0; b < 20; ++b) {
        for (int lane = 0; lane < 4; ++lane) {
            int32_t sum = 0;
            for (int group = 0; group < 4; ++group) {
                const int i = 34*b+2 + group*8 + lane*2;
                sum += (int)w[i]*a[i] + (int)w[i+1]*a[i+1];
            }
            partial[4*b+lane] = sum;
        }
    }
    if (getenv("KHC_MOCK_CORRUPT")) partial[0] += 1;
    return 0;
}
