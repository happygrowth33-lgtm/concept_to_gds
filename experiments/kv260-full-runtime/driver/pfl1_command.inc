/* SPDX-License-Identifier: GPL-2.0-only */
/* Caller serializes all commands and snapshot reads with the device mutex. */
static int pfl1_check_request(struct pfl1_dev *d, const struct pfl1_run *r,
                              u32 blocks, u32 *len, u32 *count)
{
    if (r->reserved || r->reserved2 || !r->rows || r->rows > PFL1_MAX_ROWS ||
        !r->batch || r->batch > PFL1_MAX_BATCH)
        return -EINVAL;
    *len = ALIGN(34U * blocks, 16) * r->batch + ALIGN(34U * blocks * r->rows, 16);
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

#include "pfl_dma_valid.inc"

static int pfl1_launch(struct pfl1_dev *d, const struct pfl1_run *r, u32 len,
                       struct pfl1_stats *s, s64 *result, struct pfl1_transfer *x, u32 blocks)
{
    u32 row, tok, idx = 0;
    u32 status = readl(d->regs + STATUS);
    u64 started, terminal;
    int err;

    s->status = status;
    if ((status & BUSY) || (d->pending && !pfl1_drained(status)))
        return -EBUSY;
    d->pending = true;
    writel(blocks, d->regs + BLOCKS);
    writel(lower_32_bits(d->dma + r->offset), d->regs + BASE);
    writel(len, d->regs + LENGTH);
    writel(r->rows, d->regs + ROWS);
    writel(r->batch, d->regs + BATCH);
    if (x->dma_mode) {
        writel(lower_32_bits(d->out_dma), d->regs + OUT_BASE);
        writel(8 * r->rows * r->batch, d->regs + OUT_LEN);
    }
    dma_wmb();
    started = ktime_get_ns();
    writel(x->dma_mode ? 3 : 1, d->regs + START);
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
    if (d->has_output_dma) {
        x->write_bytes = readl(d->regs + WRITE_BYTES);
        x->b_responses = readl(d->regs + B_RESPONSES);
        x->write_fault = readl(d->regs + WRITE_FAULT);
    }
    if (!(status & DONE) || !s->cycles || s->bytes != len ||
        s->rows_done != r->rows || s->emitted != r->rows * r->batch ||
        s->act_beats != DIV_ROUND_UP(34U * blocks,16) * r->batch ||
        s->weight_beats != DIV_ROUND_UP(34U * blocks * r->rows, 16)) {
        err = -EIO;
    } else if (x->dma_mode && !pfl_dma_valid(r->rows, r->batch, x->write_bytes,
                                             x->b_responses, x->write_fault)) {
        err = -EIO;
    } else if (!x->dma_mode && (x->write_bytes || x->b_responses || x->write_fault)) {
        err = -EIO;
    } else if (s->flags) {
        err = -ERANGE;
    } else if (status & FAULT) {
        err = -EIO;
    } else if (x->dma_mode) {
        dma_rmb();
        idx = r->row_count * r->token_count;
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
    s->result_words = x->dma_mode ? 0 : idx * 2;
    return err;
}

static long pfl1_submit(struct pfl1_dev *d, void __user *arg, u64 entry_ns, unsigned int cmd)
{
    struct pfl1_projection job = {};
    struct pfl1_transfer *x = &job.transfer;
    struct pfl1_run *r = &x->run;
    s64 *result = NULL;
    u32 len, count;
    u64 copy_started;
    int err;
    size_t command_size = cmd==PFL1_PROJECT ? sizeof(job) : cmd==PFL1_TRANSFER ? sizeof(*x) : sizeof(*r);
    job.blocks = 20;

    if (copy_from_user(&job, arg, command_size))
        return -EFAULT;
    if (!job.blocks || job.blocks>64 || job.reserved || (cmd==PFL1_PROJECT && x->dma_mode!=1))
        return -EINVAL;
    if (x->dma_mode > 1)
        return -EINVAL;
    if (x->dma_mode && !d->has_output_dma)
        return -EOPNOTSUPP;
    x->write_bytes = x->b_responses = x->write_fault = 0;
    x->result_copy_ns = 0;
    memset(&r->stats, 0, sizeof(r->stats));
    err = pfl1_check_request(d, r, job.blocks, &len, &count);
    if (err) return err;
    if (count && !x->dma_mode) {
        result = kvmalloc_array(count, sizeof(*result), GFP_KERNEL);
        if (!result) return -ENOMEM;
    }
    err = pfl1_launch(d, r, len, &r->stats, result, x, job.blocks);
    if (!err && count) {
        char __user *dest = u64_to_user_ptr(r->result_ptr);
        u64 *scores = d->out;
        copy_started = ktime_get_ns();
        if (!x->dma_mode) {
            if (copy_to_user(dest, result, count * sizeof(*scores))) err = -EFAULT;
        } else if (!r->token_first && r->token_count == r->batch) {
            if (copy_to_user(dest, scores + r->row_first * r->batch,
                             count * sizeof(*scores))) err = -EFAULT;
        } else {
            u32 row;
            for (row = 0; row < r->row_count; row++) {
                u32 src = (r->row_first + row) * r->batch + r->token_first;
                size_t step = r->token_count * sizeof(*scores);
                if (copy_to_user(dest + row * step, scores + src, step)) {
                    err = -EFAULT;
                    break;
                }
            }
        }
        x->result_copy_ns = ktime_get_ns() - copy_started;
    }
    kvfree(result);
    r->stats.kernel_ns = ktime_get_ns() - entry_ns;
    if (copy_to_user(arg, &job, command_size))
        return -EFAULT;
    return err;
}
