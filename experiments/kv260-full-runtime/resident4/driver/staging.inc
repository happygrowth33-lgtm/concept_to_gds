// SPDX-License-Identifier: GPL-2.0-only
static int load_chunk(struct gde_dev *d, const struct gd4_load *l)
{
    struct gd4_info info;
    struct gd4_quiet q;
    struct gde_mem *m;
    u32 i, size;
    int err;

    get_info(d, &info);
    if (!info.executable)
        return -EOPNOTSUPP;
    if (d->sealed || d->poison)
        return -EPERM;
    quiet(d, &q);
    if (!q.quiescent)
        return -EBUSY;
    if (l->arena < 1 || l->arena > GD4_ARENAS || !(IMMUTABLE_MASK & BIT(l->arena)) ||
        !l->src || l->reserved || !l->bytes || l->bytes > GD4_LOAD_MAX)
        return -EINVAL;
    i = l->arena - 1;
    size = arena_size[i];
    m = &d->mem[i];
    if (l->offset != m->filled || l->offset > size || l->bytes > size - l->offset)
        return -EINVAL;
    err = ensure_memory(d);
    if (err)
        return err;
    if (copy_from_user(m->cpu + l->offset, u64_to_user_ptr(l->src), l->bytes))
        return -EFAULT;
    m->filled += l->bytes;
    if (m->filled == size) {
        err = verify_digest(m->cpu, size, arena_sha[i]);
        if (err) {
            m->filled = 0;
            return err;
        }
        d->loaded |= BIT(l->arena);
    }
    return 0;
}
