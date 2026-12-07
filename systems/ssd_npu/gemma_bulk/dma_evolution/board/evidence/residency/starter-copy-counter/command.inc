// SPDX-License-Identifier: GPL-2.0-only
/* Reg operations are shared with the deterministic hardware double. Device
 * mutex covers programming, all launches, polling, and inspect/recovery. */
enum {
    ID=0x00, START=0x04, STATUS=0x08, BASE=0x0c, LENGTH=0x10, ROWS=0x14,
    BATCH=0x18, CYCLES=0x1c, BYTES=0x20, ROWS_DONE=0x24, EMITTED=0x28,
    FLAGS=0x2c, ACT_BEATS=0x30, WEIGHT_BEATS=0x34, DMA_CAP=0x38,
    OUT_BASE=0x3c, OUT_LEN=0x40, WRITE_BYTES=0x44, RESPONSES=0x48,
    WRITE_FAULT=0x4c, PRG_CAP=0x50, BLOCKS=0x54, SPN_CAP=0x60,
    WEIGHT_BASE=0x64, MODE=0x68, LEAF_CAP=0x6c, BUSY=1, DONE=2, FAULT=4
};
static bool valid_shape(const struct prj4_job *j)
{
    return j->rows && j->rows <= 4096 && j->batch == 1 &&
           (j->blocks == 20 || j->blocks == 32 || j->blocks == 64);
}

static void partition(struct prj4_job *j)
{
    u32 units = (j->rows + 1) / 2, q = units / 4, m = units % 4;
    u32 p;

    for (p = 0; p < PRJ4_WORKERS; p++) {
        struct prj4_child *c = &j->child[p];

        c->first = 2 * (p * q + min(p, m));
        c->count = c->first >= j->rows ? 0 :
                   min(2 * (q + (p < m)), j->rows - c->first);
    }
}

static bool drained(u32 s)
{
    return !(s & BUSY) && (s & (DONE | FAULT));
}

static void inspect(struct prj4_dev *d, struct prj4_quiet *q)
{
    u32 p, busy = 0;

    for (p = 0; p < PRJ4_WORKERS; p++) {
        q->status[p] = reg_read(d, p, STATUS);
        if (drained(q->status[p]))
            d->pending &= ~BIT(p);
        busy |= q->status[p] & BUSY;
    }
    q->pending_mask = d->pending;
    q->quiescent = !(busy || d->pending);
}

static bool capture(struct prj4_dev *d, u32 p, struct prj4_child *c, u32 stride)
{
    u32 act = ALIGN(stride, 16), weight = ALIGN(c->count * stride, 16);
    u32 beats = DIV_ROUND_UP(c->count, 2);

    c->cycles = reg_read(d, p, CYCLES);
    c->bytes = reg_read(d, p, BYTES);
    c->rows_done = reg_read(d, p, ROWS_DONE);
    c->emitted = reg_read(d, p, EMITTED);
    c->flags = reg_read(d, p, FLAGS);
    c->act_beats = reg_read(d, p, ACT_BEATS);
    c->weight_beats = reg_read(d, p, WEIGHT_BEATS);
    c->write_bytes = reg_read(d, p, WRITE_BYTES);
    c->b_responses = reg_read(d, p, RESPONSES);
    c->write_fault = reg_read(d, p, WRITE_FAULT);
    return c->status == DONE && c->cycles && !c->flags && !c->write_fault &&
           c->bytes == act + weight && c->act_beats == act / 16 &&
           c->weight_beats == weight / 16 && c->rows_done == c->count &&
           c->emitted == c->count && c->write_bytes == c->count * 8 &&
           c->b_responses >= DIV_ROUND_UP(beats, 16) && c->b_responses <= beats;
}

static int launch_at(struct prj4_dev *d, struct prj4_job *j, const u32 *weight_dma, u32 spin_us)
{
    u32 p, stride = 34 * j->blocks;
    u64 start;

    for (p = 0; p < PRJ4_WORKERS; p++) {
        struct prj4_child *c = &j->child[p];

        if (!c->count)
            continue;
        reg_write(d, p, MODE, 1);
        reg_write(d, p, BASE, d->mem[ACT].dma);
        reg_write(d, p, WEIGHT_BASE, weight_dma ? weight_dma[p] : d->mem[WEIGHT0 + p].dma);
        reg_write(d, p, LENGTH, ALIGN(stride, 16) + ALIGN(c->count * stride, 16));
        reg_write(d, p, ROWS, c->count);
        reg_write(d, p, BATCH, 1);
        reg_write(d, p, BLOCKS, j->blocks);
        reg_write(d, p, OUT_BASE, d->mem[OUTPUT].dma + c->first * 8);
        reg_write(d, p, OUT_LEN, c->count * 8);
    }
    dma_wmb();
    start = ktime_get_ns();
    for (p = 0; p < PRJ4_WORKERS; p++) {
        if (!j->child[p].count)
            continue;
        d->pending |= BIT(p);
        reg_write(d, p, START, 3);
        j->launched_mask |= BIT(p);
    }
    do {
        for (p = 0; p < PRJ4_WORKERS; p++) {
            struct prj4_child *c = &j->child[p];

            if (!(d->pending & BIT(p)))
                continue;
            c->status = reg_read(d, p, STATUS);
            if (!drained(c->status))
                continue;
            d->pending &= ~BIT(p);
            j->completed_mask |= BIT(p);
            if (capture(d, p, c, stride))
                j->valid_mask |= BIT(p);
        }
        j->command_ns = ktime_get_ns() - start;
        if (!d->pending)
            return j->valid_mask == j->launched_mask ? 0 : -EIO;
        if (j->command_ns >= PRJ4_DEADLINE_NS)
            return -ETIMEDOUT;
        if (j->command_ns < (u64)spin_us * 1000)
            cpu_relax();
        else
            usleep_range(10, 40);
    } while (true);
}

static int launch(struct prj4_dev *d, struct prj4_job *j)
{
    return launch_at(d, j, NULL, 0);
}
