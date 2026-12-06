/* SPDX-License-Identifier: GPL-2.0-only */
/* Included after the shared low-DDR transfer primitives in khb.c. */

static int khh_validate_lane(const struct khh_lane *r, u32 port, u32 rows,
                             u32 length)
{
    u32 count = min(rows, 4U);
    u32 i, j, first = port * rows;

    if (r->rows != rows || r->beats != length / 16)
        return -EIO;
    if (r->flags)
        return -ERANGE;
    if (r->valid_mask != (1U << count) - 1)
        return -EIO;
    for (i = 0; i < count; i++) {
        if (r->id[i] < first || r->id[i] >= first + rows)
            return -EIO;
        if (i && (r->score[i-1] < r->score[i] ||
                  (r->score[i-1] == r->score[i] && r->id[i-1] >= r->id[i])))
            return -EIO;
        for (j = 0; j < i; j++)
            if (r->id[i] == r->id[j])
                return -EIO;
    }
    return 0;
}

/* Results are frozen by the hardware until the next start. Device mutex
 * covers every low/high pair and the two banks. */
static u64 khh_word_pair(void __iomem *base)
{
    u32 lo = readl(base);
    u32 hi = readl(base + 4);

    return (u64)hi << 32 | lo;
}

static long khh_head(struct khb_dev *d, void __user *arg)
{
    struct khh_head in, out = {};
    struct khb_run run = { .mode = 3 };
    u32 len, i, j;
    u64 start;
    int err;

    if (copy_from_user(&in, arg, sizeof(in)))
        return -EFAULT;
    if (in.reserved || in.rows < 2 || in.rows > KHH_MAX_ROWS_PER_PORT ||
        (in.rows & 1))
        return -EINVAL;
    len = KHH_HEADER_BYTES + KHH_ROW_BYTES * in.rows;
    for (i = 0; i < 2; i++) {
        if (!valid_range(d, in.offset[i], len))
            return -EINVAL;
        run.offset[i] = out.offset[i] = in.offset[i];
        run.length[i] = len;
    }
    if (in.offset[0] < in.offset[1] + len && in.offset[1] < in.offset[0] + len)
        return -EINVAL;
    out.rows = in.rows;
    start = ktime_get_ns();
    err = khb_command(d, &run);
    out.status = run.status;
    out.cycles = run.cycles;
    memcpy(out.bytes, run.bytes, sizeof(out.bytes));
    memcpy(out.byte_xor, run.checksum, sizeof(out.byte_xor));
    if (!err) {
        for (i = 0; i < 2; i++) {
            void __iomem *bank = d->regs + 0x100 + 0x80 * i;
            struct khh_lane *lane = &out.lane[i];
            u32 state = readl(bank);
            int check;

            lane->flags = state & 3;
            lane->valid_mask = (state >> 8) & 15;
            lane->rows = readl(bank + 4);
            lane->beats = readl(bank + 8);
            lane->checksum = khh_word_pair(bank + 0x0c);
            for (j = 0; j < 4; j++) {
                void __iomem *rank = bank + 0x20 + 12 * j;
                lane->id[j] = readl(rank);
                lane->score[j] = (s64)khh_word_pair(rank + 4);
            }
            check = khh_validate_lane(lane, i, in.rows, len);
            if (state & ~0xf03U)
                check = -EIO;
            if (check && (!err || check == -EIO))
                err = check;
        }
    }
    out.wall_ns = ktime_get_ns() - start;
    if (copy_to_user(arg, &out, sizeof(out)))
        return -EFAULT;
    return err;
}
