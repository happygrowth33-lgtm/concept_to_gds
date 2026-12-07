/* SPDX-License-Identifier: GPL-2.0-only */
/* Caller serializes all commands and snapshot reads with the device mutex. */
static int pfl1_check_request(struct pfl1_dev *d, const struct pfl1_run *r,
                              u32 *len, u32 *count)
{
    if (r->reserved || r->reserved2 || !r->rows || r->rows > PFL1_MAX_ROWS ||
        !r->batch || r->batch > PFL1_MAX_BATCH)
        return -EINVAL;
    *len = PFL1_ACT_STRIDE * r->batch + ALIGN(PFL1_ROW_BYTES * r->rows, 16);
    if ((r->offset & 15) || r->offset > d->info.buffer_bytes ||
        *len > d->info.buffer_bytes - r->offset)
        return -EINVAL;
    if (!r->row_count || !r->token_count) {
        *count = 0;
        return (r->row_first || r->token_first || r->row_count || r->token_count ||
                r->result_ptr || r->result_capacity) ? -EINVAL : 0;
    }
    if (r->row_first >= r->rows || r->row_count > r->rows - r->row_first ||
        r->token_first >= r->batch || r->token_count > r->batch - r->token_first)
        return -EINVAL;
    *count = r->row_count * r->token_count;
    if (r->result_capacity < *count || !r->result_ptr)
        return -EINVAL;
    if (!access_ok(u64_to_user_ptr(r->result_ptr), *count * sizeof(s64)))
        return -EFAULT;
    return 0;
}

static bool pfl1_drained(u32 status)
{
    return !(status & BUSY) && (status & (DONE | FAULT));
}

static int pfl1_launch(struct pfl1_dev *d, const struct pfl1_run *r, u32 len,
                       struct pfl1_stats *s, s64 *result)
{
    u32 row, tok, idx = 0;
    u32 status = readl(d->regs + STATUS);
    u64 started, terminal;
    int err;

    s->status = status;
    if ((status & BUSY) || (d->pending && !pfl1_drained(status)))
        return -EBUSY;
    d->pending = true;
    writel(lower_32_bits(d->dma + r->offset), d->regs + BASE);
    writel(len, d->regs + LENGTH);
    writel(r->rows, d->regs + ROWS);
    writel(r->batch, d->regs + BATCH);
    dma_wmb();
    started = ktime_get_ns();
    writel(1, d->regs + START);
    err = readl_poll_timeout(d->regs + STATUS, status, pfl1_drained(status), 10, TIMEOUT_US);
    terminal = ktime_get_ns();
    s->status = status;
    s->command_ns = terminal - started;
    if (err)
        return err; /* outstanding DMA retains its buffer and clock */
    d->pending = false;
    s->cycles = readl(d->regs + CYCLES);
    s->bytes = readl(d->regs + BYTES);
    s->rows_done = readl(d->regs + ROWS_DONE);
    s->emitted = readl(d->regs + EMITTED);
    s->flags = readl(d->regs + FLAGS);
    s->act_beats = readl(d->regs + ACT_BEATS);
    s->weight_beats = readl(d->regs + WEIGHT_BEATS);
    if (!(status & DONE) || !s->cycles || s->bytes != len ||
        s->rows_done != r->rows || s->emitted != r->rows * r->batch ||
        s->act_beats != 43 * r->batch ||
        s->weight_beats != DIV_ROUND_UP(PFL1_ROW_BYTES * r->rows, 16)) {
        err = -EIO;
    } else if (s->flags) {
        err = -ERANGE;
    } else if (status & FAULT) {
        err = -EIO;
    } else {
        for (row = 0; row < r->row_count; ++row) {
            for (tok = 0; tok < r->token_count; ++tok) {
                u32 slot = 8 * (r->row_first + row) + r->token_first + tok;
                void __iomem *word = d->regs + RESULTS + 8 * slot;
                u32 lo = readl(word);
                u32 hi = readl(word + 4);
                result[idx++] = (s64)(((u64)hi << 32) | lo);
            }
        }
    }
    s->readback_ns = ktime_get_ns() - terminal;
    s->result_bytes = idx * sizeof(s64);
    s->result_words = idx * 2;
    return err;
}

static long pfl1_submit(struct pfl1_dev *d, void __user *arg, u64 entry_ns)
{
    struct pfl1_run r;
    s64 *result = NULL;
    u32 len, count;
    int err;

    if (copy_from_user(&r, arg, sizeof(r)))
        return -EFAULT;
    err = pfl1_check_request(d, &r, &len, &count);
    if (err)
        return err;
    if (count) {
        result = kvmalloc_array(count, sizeof(*result), GFP_KERNEL);
        if (!result)
            return -ENOMEM;
    }
    memset(&r.stats, 0, sizeof(r.stats));
    err = pfl1_launch(d, &r, len, &r.stats, result);
    if (!err && count && copy_to_user(u64_to_user_ptr(r.result_ptr), result, count*sizeof(*result)))
        err = -EFAULT;
    kvfree(result);
    r.stats.kernel_ns = ktime_get_ns() - entry_ns;
    if (copy_to_user(arg, &r, sizeof(r)))
        return -EFAULT;
    return err;
}
