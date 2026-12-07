/* SPDX-License-Identifier: GPL-2.0-only */
/* All body weight copies (resident and legacy) use this path. Account only
 * actual copied bytes, including a short copy, in its current epoch. */
static size_t copy_weight_from_user(struct prj4_dev *d, void *dst,
                                    const void __user *src, size_t bytes)
{
    size_t left = copy_from_user(dst, src, bytes);
    d->weight_copy_total += bytes - left;
    if (d->r.state.epoch) {
        if (d->r.state.sealed)
            d->r.state.warm_weight_user_bytes += bytes - left;
        else
            d->r.state.load_weight_user_bytes += bytes - left;
    }
    return left;
}
