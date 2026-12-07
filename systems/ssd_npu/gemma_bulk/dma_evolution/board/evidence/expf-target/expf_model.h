// Model of the single-precision exp used by glibc 2.27 and later (ARM
// optimized routines, sysdeps/ieee754/flt-32/e_expf.c), written with the
// operations a hardware block needs: one float-to-double conversion, double
// multiply and add, round to integer, a 32-entry 64-bit table, and one
// double-to-float rounding. FUSED selects fused multiply-add for the three
// polynomial steps, which is what a compiler may emit on AArch64.
#include <math.h>
#include <stdint.h>
#include <string.h>

static const uint64_t EXPF_TABLE[32] = {
#include "table.inc"
};
static inline double expf_as_double(uint64_t u) { double d; memcpy(&d, &u, 8); return d; }
static inline uint32_t expf_bits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }

static inline float expf_model(float x, int fused) {
    const double inv_ln2_n = 0x1.71547652b82fep+0 * 32;
    const double c0 = 0x1.c6af84b912394p-5 / 32 / 32 / 32;
    const double c1 = 0x1.ebfce50fac4f3p-3 / 32 / 32;
    const double c2 = 0x1.62e42ff0c52d6p-1 / 32;
    const uint32_t top = (expf_bits(x) >> 20) & 0x7ff;
    if (top >= ((expf_bits(88.0f) >> 20) & 0x7ff)) {
        if (expf_bits(x) == expf_bits(-INFINITY)) return 0.0f;
        if (top >= 0x7f8) return x + x;
        if (x > 0x1.62e42ep6f) return INFINITY;
        if (x < -0x1.9fe368p6f) return 0.0f;
    }
    const double xd = (double)x;
    double z = inv_ln2_n * xd;
    const double kd = round(z);                    // ties away from zero (AArch64 frinta)
    const uint64_t ki = (uint64_t)(int64_t)kd;
    const double r = z - kd;
    const double s = expf_as_double(EXPF_TABLE[ki % 32] + (ki << 47));
    double y;
    const double r2 = r * r;
    if (fused) {
        z = fma(c0, r, c1);
        y = fma(c2, r, 1.0);
        y = fma(z, r2, y);
    } else {
        const double m0 = c0 * r; z = m0 + c1;
        const double m1 = c2 * r; y = m1 + 1.0;
        const double m2 = z * r2; y = m2 + y;
    }
    y = y * s;
    return (float)y;
}
