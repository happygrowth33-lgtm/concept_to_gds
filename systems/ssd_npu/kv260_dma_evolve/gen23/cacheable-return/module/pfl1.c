// SPDX-License-Identifier: GPL-2.0-only
/* KV260 prefill HP2 DMA and AXI-Lite result interface, Linux 5.15. */
#include <linux/clk.h>
#include <linux/compat.h>
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/iommu.h>
#include <linux/iopoll.h>
#include <linux/ktime.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of_address.h>
#include <linux/platform_device.h>
#include <linux/scatterlist.h>
#include <linux/uaccess.h>
#include <linux/slab.h>
#include <linux/wait.h>
#include "pfl1.h"

enum {
    ID = 0x00, START = 0x04, STATUS = 0x08, BASE = 0x0c, LENGTH = 0x10,
    ROWS = 0x14, BATCH = 0x18, CYCLES = 0x1c, BYTES = 0x20,
    ROWS_DONE = 0x24, EMITTED = 0x28, FLAGS = 0x2c, ACT_BEATS = 0x30,
    WEIGHT_BEATS = 0x34, DMA_TAG = 0x38, OUT_BASE = 0x3c, OUT_LEN = 0x40,
    WRITE_BYTES = 0x44, B_RESPONSES = 0x48, WRITE_FAULT = 0x4c, RESULTS = 0x40000, BUSY = 1, DONE = 2, FAULT = 4
};
#define DMA_LIMIT (1ULL << 31)
#define OUT_CAPACITY (8U * PFL1_MAX_ROWS * PFL1_MAX_BATCH)
#define TIMEOUT_US 2000000

static unsigned int buffer_mib = 64;
module_param(buffer_mib, uint, 0444);
MODULE_PARM_DESC(buffer_mib, "Coherent low-DDR buffer in MiB (1..192)");

struct pfl1_dev {
    struct device *dev;
    void __iomem *regs;
    struct clk *pl0_ref;
    struct miscdevice misc;
    struct mutex lock;
    wait_queue_head_t clients;
    bool opened;
    bool removing;
    bool pending;
    void *buffer;
    dma_addr_t dma;
    struct pfl1_info info;
    bool has_output_dma;
    struct page *out_pages;
    size_t out_device_bytes;
    void *out;
    dma_addr_t out_dma;
};

/* Prove every allocated byte is backed by the same low DDR addresses the
 * non-snooping PL masters will issue. A CPU virtual address or IOVA alone
 * cannot establish this property. */
static int pfl1_check_dma(struct pfl1_dev *d, void *buf, dma_addr_t addr, size_t size)
{
    struct sg_table sgt;
    struct scatterlist *sg;
    u64 covered = 0;
    bool valid = true;
    int i, err;

    if (addr >= DMA_LIMIT || (addr & 15) ||
        size > DMA_LIMIT - addr)
        return -ERANGE;
    err = dma_get_sgtable(d->dev, &sgt, buf, addr, size);
    if (err)
        return err;
    for_each_sg(sgt.sgl, sg, sgt.orig_nents, i) {
        if (!sg->length || sg->length > size - covered ||
            sg_phys(sg) != (u64)addr + covered) {
            valid = false;
            break;
        }
        covered += sg->length;
    }
    sg_free_table(&sgt);
    return valid && covered == size ? 0 : -ERANGE;
}

/* dma_alloc_pages returns a cacheable direct mapping on this arm64 target.
 * Prove the CPU mapping and the single linear HP address agree on every page. */
static int pfl1_check_output(struct pfl1_dev *d)
{
    size_t offset;

    if (!d->out || !IS_ALIGNED(d->out_dma, PAGE_SIZE) ||
        d->out_dma >= DMA_LIMIT || OUT_CAPACITY > DMA_LIMIT - d->out_dma)
        return -ERANGE;
    for (offset = 0; offset < OUT_CAPACITY; offset += PAGE_SIZE) {
        void *cpu = (char *)d->out + offset;

        if (!virt_addr_valid(cpu) ||
            page_to_phys(virt_to_page(cpu)) != (u64)d->out_dma + offset)
            return -ERANGE;
    }
    return 0;
}

static void pfl1_free_output(struct pfl1_dev *d)
{
    if (d->out_pages)
        dma_free_pages(d->dev, OUT_CAPACITY, d->out_pages, d->out_dma,
                       DMA_FROM_DEVICE);
}

#include "output_epoch.inc"

/* A timed-out command still owns its source memory. Permit the read-only
 * shutdown inspector but keep a new writable file or any new mmap out until
 * an actual terminal indication. An existing VMA keeps its own file alive. */
static bool pfl1_quarantined(struct pfl1_dev *d)
{
    u32 status;

    if (!d->pending)
        return false;
    status = readl(d->regs + STATUS);
    pfl1_finish_epoch(d, status);
    return d->pending;
}

static int pfl1_open(struct inode *inode, struct file *file)
{
    struct pfl1_dev *d = container_of(file->private_data, struct pfl1_dev, misc);
    int err = 0;

    mutex_lock(&d->lock);
    if (d->removing)
        err = -ENODEV;
    else if (d->opened || ((file->f_mode & FMODE_WRITE) && pfl1_quarantined(d)))
        err = -EBUSY;
    else {
        file->private_data = d;
        d->opened = true;
    }
    mutex_unlock(&d->lock);
    return err;
}

static int pfl1_release(struct inode *inode, struct file *file)
{
    struct pfl1_dev *d = file->private_data;

    mutex_lock(&d->lock);
    d->opened = false;
    wake_up_all(&d->clients);
    mutex_unlock(&d->lock);
    return 0;
}

static int pfl1_mmap(struct file *file, struct vm_area_struct *vma)
{
    struct pfl1_dev *d = file->private_data;
    int err;

    /* mmap holds mmap_lock; the ioctl owner may fault during user copies. */
    if (!mutex_trylock(&d->lock))
        return -EBUSY;
    if (d->removing)
        err = -ENODEV;
    else if (pfl1_quarantined(d))
        err = -EBUSY;
    else if (vma->vm_pgoff || vma->vm_end - vma->vm_start != d->info.buffer_bytes ||
             !(vma->vm_flags & VM_SHARED) || (vma->vm_flags & VM_EXEC))
        err = -EINVAL;
    else {
        vma->vm_flags &= ~VM_MAYEXEC;
        vma->vm_flags |= VM_DONTEXPAND | VM_DONTDUMP;
        err = dma_mmap_coherent(d->dev, vma, d->buffer, d->dma, d->info.buffer_bytes);
    }
    mutex_unlock(&d->lock);
    return err;
}

#include "pfl1_command.inc"

static long pfl1_quiescent(struct pfl1_dev *d, void __user *arg)
{
    struct pfl1_quiescence q = {};

    q.status = readl(d->regs + STATUS);
    pfl1_finish_epoch(d, q.status);
    q.pending = d->pending;
    q.quiescent = !(q.status & BUSY) && !q.pending;
    return copy_to_user(arg, &q, sizeof(q)) ? -EFAULT : 0;
}

static long pfl1_ioctl(struct file *file, unsigned int cmd, unsigned long value)
{
    struct pfl1_dev *d = file->private_data;
    void __user *arg = (void __user *)value;
    long err;
    u64 entry_ns = ktime_get_ns();

    if (mutex_lock_interruptible(&d->lock))
        return -ERESTARTSYS;
    if (d->removing)
        err = -ENODEV;
    else if ((cmd == PFL1_RUN || cmd == PFL1_TRANSFER) && !(file->f_mode & FMODE_WRITE))
        err = -EBADF;
    else if (cmd == PFL1_GET_INFO) {
        d->info.pl0_ref_hz = clk_get_rate(d->pl0_ref);
        err = copy_to_user(arg, &d->info, sizeof(d->info)) ? -EFAULT : 0;
    } else if (cmd == PFL1_QUIESCENT)
        err = pfl1_quiescent(d, arg);
    else if (cmd == PFL1_RUN || cmd == PFL1_TRANSFER)
        err = pfl1_submit(d, arg, entry_ns, cmd == PFL1_TRANSFER);
    else
        err = -ENOTTY;
    mutex_unlock(&d->lock);
    return err;
}

static const struct file_operations pfl1_fops = {
    .owner = THIS_MODULE, .open = pfl1_open, .release = pfl1_release,
    .mmap = pfl1_mmap, .unlocked_ioctl = pfl1_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl = compat_ptr_ioctl,
#endif
    .llseek = no_llseek,
};

static void pfl1_disable_clk(void *ref)
{
    clk_disable_unprepare(ref);
}

static int pfl1_probe(struct platform_device *pdev)
{
    struct device *dev = &pdev->dev;
    struct iommu_domain *domain = iommu_get_domain_for_dev(dev);
    struct resource *res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
    struct pfl1_dev *d;
    int err;

    if (!res || res->start != 0xa0100000 || resource_size(res) != 0x80000 ||
        !buffer_mib || buffer_mib > 192)
        return -EINVAL;
    if (of_dma_is_coherent(dev->of_node) || (domain && domain->type != IOMMU_DOMAIN_IDENTITY))
        return dev_err_probe(dev, -EINVAL, "requires non-snooping HP, identity DMA addressing\n");
    d = devm_kzalloc(dev, sizeof(*d), GFP_KERNEL);
    if (!d)
        return -ENOMEM;
    d->dev = dev;
    d->pl0_ref = devm_clk_get(dev, "pl0_ref");
    if (IS_ERR(d->pl0_ref))
        return dev_err_probe(dev, PTR_ERR(d->pl0_ref), "PL0 reference clock unavailable\n");
    err = clk_prepare_enable(d->pl0_ref);
    if (err)
        return dev_err_probe(dev, err, "unable to enable PL0 reference clock\n");
    err = devm_add_action_or_reset(dev, pfl1_disable_clk, d->pl0_ref);
    if (err)
        return err;
    if (!clk_get_rate(d->pl0_ref))
        return dev_err_probe(dev, -EINVAL, "PL0 reference rate unknown\n");
    dev_info(dev, "PL0 reference clock: %lu Hz\n", clk_get_rate(d->pl0_ref));
    d->regs = devm_ioremap_resource(dev, res);
    if (IS_ERR(d->regs))
        return PTR_ERR(d->regs);
    d->info.device_id = readl(d->regs + ID);
    if (d->info.device_id != PFL1_ID)
        return dev_err_probe(dev, -ENODEV, "unrecognized prefill device ID\n");
    if (readl(d->regs + STATUS) & BUSY)
        return -EBUSY;
    err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(31));
    if (err) {
        dev_info(dev, "31-bit platform DMA mask refused (%d); trying 32-bit allocator mask\n", err);
        /* Some direct DMA ops require a 32-bit minimum allocator mask.
         * pfl1_check_dma() below still enforces the actual 31-bit address
         * window and verifies every segment before publishing the device. */
        err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
        if (err)
            return dev_err_probe(dev, err, "platform refused 32-bit DMA allocator mask\n");
    }
    d->info.abi_version = PFL1_ABI_VERSION;
    d->info.buffer_bytes = buffer_mib << 20;
    d->buffer = dma_alloc_coherent(dev, d->info.buffer_bytes, &d->dma, GFP_KERNEL);
    if (!d->buffer)
        return dev_err_probe(dev, -ENOMEM, "DMA allocation failed for %u MiB\n", buffer_mib);
    err = pfl1_check_dma(d, d->buffer, d->dma, d->info.buffer_bytes);
    if (err) {
        dev_err(dev, "unable to verify contiguous low-DDR DMA region: %d\n", err);
        goto free_buffer;
    }
    d->has_output_dma = readl(d->regs + DMA_TAG) == PFL1_DMA_TAG;
    if (d->has_output_dma) {
        /* Kernel-private and never mapped to a process. Maximum result length
         * is a whole number of pages and writable bursts stay in this region. */
        BUILD_BUG_ON(OUT_CAPACITY % PAGE_SIZE);
        d->out_pages = dma_alloc_pages(dev, OUT_CAPACITY, &d->out_dma,
                                       DMA_FROM_DEVICE, GFP_KERNEL);
        if (!d->out_pages) {
            err = -ENOMEM;
            goto free_buffer;
        }
        d->out = page_address(d->out_pages);
        err = pfl1_check_output(d);
        if (err) goto free_buffer;
        if ((u64)d->out_dma < (u64)d->dma + d->info.buffer_bytes &&
            (u64)d->dma < (u64)d->out_dma + OUT_CAPACITY) {
            err = -ERANGE;
            goto free_buffer;
        }
    }
    init_waitqueue_head(&d->clients);
    mutex_init(&d->lock);
    d->misc.minor = MISC_DYNAMIC_MINOR;
    d->misc.name = "kv260-prefill";
    d->misc.fops = &pfl1_fops;
    d->misc.parent = dev;
    d->misc.mode = 0600;
    platform_set_drvdata(pdev, d);
    err = misc_register(&d->misc);
    if (!err)
        return 0;
free_buffer:
    pfl1_free_output(d);
    dma_free_coherent(dev, d->info.buffer_bytes, d->buffer, d->dma);
    return err;
}

static int pfl1_remove(struct platform_device *pdev)
{
    struct pfl1_dev *d = platform_get_drvdata(pdev);
    u32 status;

    misc_deregister(&d->misc);
    mutex_lock(&d->lock);
    d->removing = true;
    mutex_unlock(&d->lock);
    /* The VMA holds a file reference across close and fork. No pages or
     * MMIO can be reclaimed until the last file (including mapping) closes. */
    wait_event(d->clients, !READ_ONCE(d->opened));
    mutex_lock(&d->lock);
    /* A caller timeout is not a DMA fence. Keep pages and register mapping
     * pinned until hardware confirms termination, even on a wedged device. */
    do {
        status = readl(d->regs + STATUS);
        if (!(status & BUSY) && (!d->pending || pfl1_drained(status)))
            break;
        dev_warn_ratelimited(d->dev, "waiting for PL DMA to quiesce before unbind\n");
        msleep(20);
    } while (1);
    pfl1_finish_epoch(d, status);
    mutex_unlock(&d->lock);
    pfl1_free_output(d);
    dma_free_coherent(d->dev, d->info.buffer_bytes, d->buffer, d->dma);
    return 0;
}

static const struct of_device_id pfl1_of_match[] = {
    { .compatible = "nexus,kv260-prefill-1.0" }, {}
};
MODULE_DEVICE_TABLE(of, pfl1_of_match);
static struct platform_driver pfl1_driver = {
    .probe = pfl1_probe, .remove = pfl1_remove,
    .driver = { .name = "kv260-prefill", .of_match_table = pfl1_of_match },
};
module_platform_driver(pfl1_driver);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("KV260 constrained low-DDR prefill and bounded Q40 result readback");
