// SPDX-License-Identifier: GPL-2.0-only
/* Release decision, kept free of kernel services so the host test compiles it unchanged.
 * A NULL string is an absent overlay property. The overlay must name this package's ROM
 * and arena geometry as well as a released image: the HP2 fused-FFN image reports the
 * same ID, profile, operation mask and retirement counts through the CSRs. */
#ifndef GD4_TEST_RELEASE
#include "release.h"
#endif
static bool release_match(u32 profile, const char *bitstream, const char *rom, const char *geometry)
{
    const struct gd4_release *r;

    if (!bitstream || !rom || !geometry || profile != NATIVE_2048 ||
        strcmp(rom, GD4_ROM_SHA256) || strcmp(geometry, GD4_GEOMETRY_SHA256))
        return false;
    for (r = released; r->bitstream_sha256; r++)
        if (r->profile == profile && !strcmp(bitstream, r->bitstream_sha256))
            return true;
    return false;
}
