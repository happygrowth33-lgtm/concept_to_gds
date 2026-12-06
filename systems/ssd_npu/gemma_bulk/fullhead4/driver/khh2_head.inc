/* SPDX-License-Identifier: GPL-2.0-only */
/* Included in khh2_base.c after the shared file, DMA and command primitives. */

static bool khh2_valid_inputs(struct khb_dev *d, const struct khh2_head *in)
{
    u32 len, p, q;

    if (in->reserved || in->rows < 2 || in->rows > KHH2_MAX_ROWS_PER_PORT ||
        (in->rows & 1))
        return false;
    len = KHH2_HEADER_BYTES + KHH2_ROW_BYTES * in->rows;
    for (p = 0; p < KHH2_PORTS; ++p) {
        if (!valid_range(d, in->offset[p], len))
            return false;
        /* Both endpoints are inside the capped allocation, so additions fit. */
        for (q = 0; q < p; ++q)
            if (in->offset[p] < in->offset[q] + len &&
                in->offset[q] < in->offset[p] + len)
                return false;
    }
    return true;
}

/* The latched result is stable throughout this read under the device mutex. */
static u64 khh2_read_pair(void __iomem *reg)
{
    u32 lo = readl(reg);
    u32 hi = readl(reg + 4);

    return ((u64)hi << 32) | lo;
}

static int khh2_read_lane(struct khb_dev *d, u32 p, struct khh2_head *out, u32 len)
{
    void __iomem *bank = d->regs + 0x100 + 0x80 * p;
    struct khh2_lane *lane = &out->lane[p];
    u32 count = min(out->rows, 4U);
    u32 first = p * out->rows;
    u32 state = readl(bank);
    u32 i, j;

    lane->flags = state & 3;
    lane->valid_mask = (state >> 8) & 15;
    lane->rows = readl(bank + 4);
    lane->beats = readl(bank + 8);
    lane->checksum = khh2_read_pair(bank + 0x0c);
    for (i = 0; i < 4; ++i) {
        void __iomem *entry = bank + 0x20 + 12 * i;
        lane->id[i] = readl(entry);
        lane->score[i] = (s64)khh2_read_pair(entry + 4);
    }
    if ((state & ~0xf03U) || lane->rows != out->rows || lane->beats != len / 16)
        return -EIO;
    if (lane->flags)
        return -ERANGE;
    if (lane->valid_mask != (1U << count) - 1)
        return -EIO;
    for (i = 0; i < count; ++i) {
        if (lane->id[i] < first || lane->id[i] >= first + out->rows)
            return -EIO;
        if (i && (lane->score[i] > lane->score[i-1] ||
                  (lane->score[i] == lane->score[i-1] && lane->id[i] <= lane->id[i-1])))
            return -EIO;
        for (j = 0; j < i; ++j)
            if (lane->id[j] == lane->id[i])
                return -EIO;
    }
    return 0;
}

static long khh2_head(struct khb_dev *d, void __user *arg)
{
    struct khh2_head in, out = {};
    int err, lane_err;
    u32 p, len;
    u64 start;

    if (copy_from_user(&in, arg, sizeof(in)))
        return -EFAULT;
    if (!khh2_valid_inputs(d, &in))
        return -EINVAL;
    out.rows = in.rows;
    memcpy(out.offset, in.offset, sizeof(out.offset));
    len = KHH2_HEADER_BYTES + KHH2_ROW_BYTES * in.rows;
    start = ktime_get_ns();
    err = khb_begin(d);
    if (err)
        goto finish;
    writel(4, d->regs + MODE);
    writel(in.rows, d->regs + 0x38);
    for (p = 0; p < KHH2_PORTS; ++p) {
        writel(lower_32_bits(d->dma + in.offset[p]), d->regs + 0x40 + 8 * p);
        writel(len, d->regs + 0x44 + 8 * p);
    }
    err = khb_start_wait(d, &out.status);
    if (err)
        goto finish;
    out.cycles = readl(d->regs + CYCLES);
    if (!out.cycles || (out.status & FAULT))
        err = -EIO;
    for (p = 0; p < KHH2_PORTS; ++p) {
        out.bytes[p] = readl(d->regs + 0x60 + 8 * p);
        out.byte_xor[p] = readl(d->regs + 0x64 + 8 * p);
        if (out.bytes[p] != len)
            err = -EIO;
    }
    if (!err) {
        for (p = 0; p < KHH2_PORTS; ++p) {
            lane_err = khh2_read_lane(d, p, &out, len);
            if (lane_err && (!err || lane_err == -EIO))
                err = lane_err;
        }
    }
finish:
    out.wall_ns = ktime_get_ns() - start;
    if (copy_to_user(arg, &out, sizeof(out)))
        return -EFAULT;
    return err;
}
