// Board job, CPU only, no FPGA. Writes the library-dependent tables:
//   gelu.bin          65,536 x uint16 (FP16), index = FP16 bit pattern of x
//   rope-local.bin    POSITIONS x 256 float32 (cos, sin pairs), freq_base 10000   (layers other than 5, 11, 17)
//   rope-global.bin   POSITIONS x 256 float32,                  freq_base 1000000 (layers 5, 11, 17)
// Build and run on the KV260:
//   cc -O2 -ffp-contract=off -fno-builtin -o board_tables board_tables.c -lm && ./board_tables 2048 && sha256sum *.bin
#include <stdio.h>
#include <stdlib.h>
#include "tables.h"
int main(int argc, char** argv) {
    const int positions = argc > 1 ? atoi(argv[1]) : 2048;
    FILE* f = fopen("gelu.bin", "wb");
    for (uint32_t i = 0; i < 65536; ++i) { const uint16_t v = tb_gelu_entry(i); fwrite(&v, 2, 1, f); }
    fclose(f);
    const char* names[2] = {"rope-local.bin", "rope-global.bin"};
    const float bases[2] = {10000.0f, 1000000.0f};
    for (int k = 0; k < 2; ++k) {
        f = fopen(names[k], "wb");
        float row[256];
        for (int p = 0; p < positions; ++p) { tb_rope_row(p, 256, bases[k], 1.0f, 1.0f, row); fwrite(row, 4, 256, f); }
        fclose(f);
    }
    printf("{\"gelu_entries\":65536,\"rope_positions\":%d,\"rope_values_per_position\":256}\n", positions);
    return 0;
}
