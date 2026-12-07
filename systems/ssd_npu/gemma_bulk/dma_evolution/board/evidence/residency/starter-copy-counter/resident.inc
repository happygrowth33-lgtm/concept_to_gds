/* SPDX-License-Identifier: GPL-2.0-only */
/* All operations hold the device mutex. The load hash covers private copies
 * in global row order. Each layer has four independent coherent extents. */
struct prj4_slot {
    const char *name;
    u32 blocks, rows, gguf_offset, packed_offset;
    const char *sha256;
};
static const struct prj4_slot catalog[PRJ4_R_SLOTS] = {
#include "catalog.inc"
};
static int slot_range(u32 id, u32 p, size_t *offset, size_t *length)
{
    const struct prj4_slot *s;
    u32 group;
    u64 width, total, rel;

    if (id >= PRJ4_R_SLOTS || p >= PRJ4_WORKERS)
        return -EINVAL;
    s = &catalog[id];
    group = id / R_PER_LAYER;
    if (!s->rows || s->rows > 4096 || s->rows % 8 ||
        (s->blocks != 20 && s->blocks != 32 && s->blocks != 64) ||
        s->packed_offset < catalog[group * R_PER_LAYER].packed_offset)
        return -EINVAL;
    width = (u64)s->rows * s->blocks * 34;
    total = (u64)s->packed_offset + width;
    rel = s->packed_offset - catalog[group * R_PER_LAYER].packed_offset;
    if ((rel | width) & 63 || total > PRJ4_R_BYTES ||
        total != (id + 1 == PRJ4_R_SLOTS ? PRJ4_R_BYTES : catalog[id+1].packed_offset))
        return -EINVAL;
    *offset = rel / 4;
    *length = width / 4;
    return 0;
}

static void release_resident(struct prj4_dev *d)
{
    unsigned int g, p;
    if (WARN_ON(d->pending))
        return;
    for (g = 0; g < R_LAYERS; g++)
        for (p = 0; p < PRJ4_WORKERS; p++)
            free_extent(d, &d->r.ext[g][p]);
    memset(&d->r, 0, sizeof(d->r));
}

static int begin_resident(struct prj4_dev *d)
{
    unsigned int g, p;
    size_t offset, length;
    int err;

    if (d->r.state.epoch || d->ready || d->pending)
        return -EBUSY;
    for (g = 0; g < R_LAYERS; g++) {
        /* All seven adjacent catalog slots have a contiguous packed span. */
        err = slot_range((g+1)*R_PER_LAYER-1, 0, &offset, &length);
        if (err) goto fail;
        for (p = 0; p < PRJ4_WORKERS; p++) {
            err = alloc_extent(d, g, p, offset+length);
            if (err) goto fail;
        }
    }
    d->r.state.epoch = next_epoch();
    return 0;
fail:
    release_resident(d);
    return err;
}

/* Returns one attempt's actual bytes copied, including a partial user fault.
 * A failed transfer invalidates the entire epoch; reopening permits a retry. */
static int load_resident(struct prj4_dev *d, const struct prj4_r_load *l)
{
    struct sha256_state hash;
    u8 sum[32], pinned[32];
    u32 p;
    size_t off, n;
    const struct prj4_slot *s;

    if (!d->r.state.epoch || l->epoch != d->r.state.epoch) return -ESTALE;
    if (d->r.poisoned || d->r.state.sealed) return -EPERM;
    if (slot_range(l->slot, 0, &off, &n) || !l->weight) return -EINVAL;
    s = &catalog[l->slot];
    if (s->rows != l->rows || s->blocks != l->blocks || s->gguf_offset != l->gguf_offset)
        return -EINVAL;
    if (d->r.loaded[l->slot]) return -EEXIST;
    if (hex2bin(pinned, s->sha256, sizeof(pinned))) return -EINVAL;
    if (l->weight > U64_MAX - 4*n || !access_ok(u64_to_user_ptr(l->weight), 4*n))
        return -EFAULT;
    sha256_init(&hash);
    for (p = 0; p < PRJ4_WORKERS; p++) {
        struct prj4_mem *m = &d->r.ext[l->slot/R_PER_LAYER][p];
        size_t left;
        if (off > m->bytes || n > m->bytes-off) {
            d->r.poisoned = true;
            return -ERANGE;
        }
        left = copy_weight_from_user(d, m->cpu+off, u64_to_user_ptr(l->weight + p*n), n);
        if (left) {
            d->r.poisoned = true;
            return -EFAULT;
        }
        sha256_update(&hash, m->cpu+off, n);
        cond_resched();
    }
    sha256_final(&hash, sum);
    if (memcmp(pinned, sum, sizeof(sum))) {
        d->r.poisoned = true;
        return -EBADMSG;
    }
    d->r.loaded[l->slot] = true;
    d->r.state.slots_loaded++;
    return 0;
}

static int seal_resident(struct prj4_dev *d, u64 epoch)
{
    unsigned int id;
    if (!d->r.state.epoch || epoch != d->r.state.epoch) return -ESTALE;
    if (d->r.poisoned || d->r.state.sealed) return -EPERM;
    if (d->r.state.slots_loaded != PRJ4_R_SLOTS ||
        d->r.state.load_weight_user_bytes != PRJ4_R_BYTES) return -ENODATA;
    for (id = 0; id < PRJ4_R_SLOTS; id++)
        if (!d->r.loaded[id]) return -ENODATA;
    d->r.state.sealed = 1;
    return 0;
}
