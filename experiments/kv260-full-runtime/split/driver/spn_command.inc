// SPDX-License-Identifier: GPL-2.0-only
/* Called under the device mutex after the owner and idle checks. */
#include "pfl_dma_valid.inc"

static bool spn_valid_shape(u32 rows, u32 blocks)
{
    return rows && rows <= SPN_MAX_ROWS && blocks && blocks <= 64;
}

static int spn_load_weight(struct spn_dev *d, void __user *arg)
{
    struct spn_load l;
    struct spn_slot *slot;
    u32 raw, padded, offset;
    bool resident;
    if (copy_from_user(&l, arg, sizeof(l)))
        return -EFAULT;
    if (!spn_valid_shape(l.rows, l.blocks) || l.resident_only > 1 || !l.src)
        return -EINVAL;
    if (d->next_handle == U64_MAX)
        return -EOVERFLOW;
    raw = l.rows * 34 * l.blocks;
    padded = ALIGN(raw, 16);
    resident = d->nslots < SPN_MAX_TENSORS && padded <= d->info.resident_bytes - d->used;
    if (!resident && (l.resident_only || padded > d->info.weight_bytes - d->info.resident_bytes))
        return -ENOSPC;
    offset = resident ? d->used : d->info.resident_bytes;
    slot = &d->slots[resident ? d->nslots : SPN_MAX_TENSORS];
    slot->handle = 0;
    if (copy_from_user(d->weights + offset, u64_to_user_ptr(l.src), raw))
        return -EFAULT;
    memset(d->weights + offset + raw, 0, padded - raw);
    l.handle = ++d->next_handle;
    l.resident = resident;
    if (copy_to_user(arg, &l, sizeof(l)))
        return -EFAULT;
    *slot = (struct spn_slot){ .handle=l.handle, .offset=offset, .rows=l.rows, .blocks=l.blocks };
    if (resident) {
        d->nslots++;
        d->used += padded;
    }
    return 0;
}

static int spn_command(struct spn_dev *d, void __user *arg)
{
    struct spn_submit j;
    struct spn_slot *slot = NULL;
    u32 i, stride, astride, weight, act, length, status, out, act_beats, weight_beats, write_fault;
    void __user *src;
    int ret;

    if (copy_from_user(&j, arg, sizeof(j)))
        return -EFAULT;
    if (!spn_valid_shape(j.rows, j.blocks) || !j.batch || j.batch > SPN_MAX_BATCH ||
        !j.handle || !j.activation || j.reserved)
        return -EINVAL;
    for (i = 0; i <= SPN_MAX_TENSORS; i++)
        if (d->slots[i].handle == j.handle) {
            slot = &d->slots[i];
            break;
        }
    if (!slot)
        return -ESTALE;
    if (slot->rows != j.rows || slot->blocks != j.blocks)
        return -EINVAL;
    stride = 34 * j.blocks;
    astride = ALIGN(stride, 16);
    weight = ALIGN(stride * j.rows, 16);
    act = astride * j.batch;
    length = weight + act;
    out = 8 * j.rows * j.batch;
    src = u64_to_user_ptr(j.activation);
    if (!access_ok(src, j.batch * stride))
        return -EFAULT;
    for (i = 0; i < j.batch; i++) {
        if (copy_from_user(d->act + i * astride, src + i * stride, stride))
            return -EFAULT;
        memset(d->act + i * astride + stride, 0, astride - stride);
    }
    d->pending = true;
    writel(1, d->regs + MODE);
    writel(lower_32_bits(d->weight_dma + slot->offset), d->regs + WEIGHT_BASE);
    writel(j.blocks, d->regs + BLOCKS);
    writel(lower_32_bits(d->act_dma), d->regs + BASE);
    writel(length, d->regs + LENGTH);
    writel(j.rows, d->regs + ROWS);
    writel(j.batch, d->regs + BATCH);
    writel(lower_32_bits(d->out_dma), d->regs + OUT_BASE);
    writel(out, d->regs + OUT_LEN);
    dma_wmb();
    writel(3, d->regs + START);
    ret = readl_poll_timeout(d->regs + STATUS, status, spn_drained(status), 10, TIMEOUT_US);
    if (ret)
        return ret;
    d->pending = false;
    j.cycles = readl(d->regs + CYCLES);
    j.flags = readl(d->regs + FLAGS);
    j.rows_done = readl(d->regs + ROWS_DONE);
    j.emitted = readl(d->regs + EMITTED);
    act_beats = readl(d->regs + ACT_BEATS);
    weight_beats = readl(d->regs + WEIGHT_BEATS);
    j.out_bytes = readl(d->regs + WRITE_BYTES);
    j.responses = readl(d->regs + B_RESPONSES);
    write_fault = readl(d->regs + WRITE_FAULT);
    if (status != DONE || !j.cycles || j.flags || j.rows_done != j.rows ||
        j.emitted != j.rows * j.batch || readl(d->regs + BYTES) != length ||
        act_beats != act / 16 || weight_beats != weight / 16 ||
        !pfl_dma_valid(j.rows, j.batch, j.out_bytes, j.responses, write_fault))
        return -EIO;
    j.act_bytes = act;
    j.weight_bytes = weight;
    dma_rmb();
    if (copy_to_user(arg, &j, sizeof(j)))
        return -EFAULT;
    d->ready = out;
    return 0;
}
