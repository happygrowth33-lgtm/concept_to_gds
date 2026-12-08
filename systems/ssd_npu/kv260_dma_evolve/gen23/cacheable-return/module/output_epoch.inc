/* SPDX-License-Identifier: GPL-2.0-only */
/* Each helper runs under d->lock. Owned bytes are always private whole pages.
 * The source remains coherent and retains the original dma_wmb at START. */
static bool pfl1_drained(u32 status)
{
    return !(status & BUSY) && (status & (DONE | FAULT));
}

static void pfl1_output_begin(struct pfl1_dev *d, size_t bytes)
{
    size_t span = PAGE_ALIGN(bytes);

    dma_sync_single_for_device(d->dev, d->out_dma, span, DMA_FROM_DEVICE);
    d->out_device_bytes = span;
}

/* No caller can return the buffer to the CPU on a timeout or a stale
 * nonterminal STATUS. PIO commands have no output ownership to transfer. */
static void pfl1_finish_epoch(struct pfl1_dev *d, u32 status)
{
    if (!d->pending || !pfl1_drained(status))
        return;
    if (d->out_device_bytes) {
        dma_sync_single_for_cpu(d->dev, d->out_dma, d->out_device_bytes,
                                DMA_FROM_DEVICE);
        d->out_device_bytes = 0;
    }
    d->pending = false;
}
