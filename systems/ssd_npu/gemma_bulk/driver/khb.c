// SPDX-License-Identifier: GPL-2.0-only
/* KV260 HP read-only transport and Q8 row interface, Linux 5.15. */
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
#include <linux/wait.h>
#include "khb.h"

enum {
    CONTROL = 0x00, ID = 0x04, MODE = 0x08, BASE0 = 0x0c,
    LEN0 = 0x10, BASE1 = 0x14, LEN1 = 0x18, CYCLES = 0x1c,
    BYTES0 = 0x20, BYTES1 = 0x24, XOR0 = 0x28, XOR1 = 0x2c,
    FEATURES = 0x30, BLOCK_COUNT = 0x34, PARTIALS = 0x100,
    BUSY = 1, DONE = 2, FAULT = 4,
};
#define DMA_LIMIT (1ULL << 31)
#define ROW_BYTES 1280U
#define TIMEOUT_US 2000000

static unsigned int buffer_mib = 32;
module_param(buffer_mib, uint, 0444);
MODULE_PARM_DESC(buffer_mib, "Coherent low-DDR buffer in MiB (1..192)");

struct khb_dev {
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
    struct khb_info info;
};

/* Prove every allocated byte is backed by the same low DDR addresses the
 * non-snooping PL masters will issue. A CPU virtual address or IOVA alone
 * cannot establish this property. */
static int khb_check_dma(struct khb_dev *d)
{
    struct sg_table sgt;
    struct scatterlist *sg;
    u64 covered = 0;
    int i, err;

    if (d->dma >= DMA_LIMIT || (d->dma & 15) ||
        d->info.buffer_bytes > DMA_LIMIT - d->dma)
        return -ERANGE;
    err = dma_get_sgtable(d->dev, &sgt, d->buffer, d->dma, d->info.buffer_bytes);
    if (err)
        return err;
    for_each_sg(sgt.sgl, sg, sgt.orig_nents, i) {
        if (!sg->length || sg_phys(sg) != (u64)d->dma + covered)
            break;
        covered += sg->length;
    }
    sg_free_table(&sgt);
    return covered == d->info.buffer_bytes ? 0 : -ERANGE;
}

static int khb_open(struct inode *inode, struct file *file)
{
    struct khb_dev *d = container_of(file->private_data, struct khb_dev, misc);
    int err = 0;

    mutex_lock(&d->lock);
    if (d->removing)
        err = -ENODEV;
    else if (d->opened)
        err = -EBUSY;
    else {
        file->private_data = d;
        d->opened = true;
    }
    mutex_unlock(&d->lock);
    return err;
}

static int khb_release(struct inode *inode, struct file *file)
{
    struct khb_dev *d = file->private_data;

    mutex_lock(&d->lock);
    d->opened = false;
    wake_up_all(&d->clients);
    mutex_unlock(&d->lock);
    return 0;
}

static int khb_mmap(struct file *file, struct vm_area_struct *vma)
{
    struct khb_dev *d = file->private_data;
    int err;

    mutex_lock(&d->lock);
    if (d->removing)
        err = -ENODEV;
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

static bool valid_range(struct khb_dev *d, u32 off, u32 len)
{
    return len && !((off | len) & 15) && off <= d->info.buffer_bytes &&
           len <= d->info.buffer_bytes - off;
}

static int khb_command(struct khb_dev *d, struct khb_run *run)
{
    u32 status;
    int err;

    status = readl(d->regs + CONTROL);
    if ((status & BUSY) || (d->pending && !(status & DONE)))
        return -EBUSY;
    d->pending = true;
    writel(run->mode, d->regs + MODE);
    writel(lower_32_bits(d->dma + run->offset[0]), d->regs + BASE0);
    writel(run->length[0], d->regs + LEN0);
    writel(run->mode == 1 ? lower_32_bits(d->dma + run->offset[1]) : 0, d->regs + BASE1);
    writel(run->length[1], d->regs + LEN1);
    dma_wmb();
    writel(1, d->regs + CONTROL);
    err = readl_poll_timeout(d->regs + CONTROL, status,
                             !(status & BUSY) && (status & DONE), 10, TIMEOUT_US);
    run->status = status;
    if (err)
        return err;
    d->pending = false;
    run->cycles = readl(d->regs + CYCLES);
    run->bytes[0] = readl(d->regs + BYTES0);
    run->bytes[1] = readl(d->regs + BYTES1);
    run->checksum[0] = readl(d->regs + XOR0);
    run->checksum[1] = readl(d->regs + XOR1);
    if (status & FAULT || !run->cycles || run->bytes[0] != run->length[0] ||
        run->bytes[1] != run->length[1])
        return -EIO;
    return 0;
}

static long khb_run(struct khb_dev *d, void __user *arg)
{
    struct khb_run in;
    struct khb_run out = {};
    u64 start;
    int err;

    if (copy_from_user(&in, arg, sizeof(in)))
        return -EFAULT;
    if (in.mode > 1 || in.reserved || !valid_range(d, in.offset[0], in.length[0]))
        return -EINVAL;
    if (in.mode == 0 && (in.length[1] || in.offset[1]))
        return -EINVAL;
    if (in.mode == 1 && (!valid_range(d, in.offset[1], in.length[1]) ||
        (in.offset[0] < in.offset[1] + in.length[1] &&
         in.offset[1] < in.offset[0] + in.length[0])))
        return -EINVAL;
    out.mode = in.mode;
    memcpy(out.offset, in.offset, sizeof(out.offset));
    memcpy(out.length, in.length, sizeof(out.length));
    start = ktime_get_ns();
    err = khb_command(d, &out);
    out.wall_ns = ktime_get_ns() - start;
    if (copy_to_user(arg, &out, sizeof(out)))
        return -EFAULT;
    return err;
}

static long khc_dot(struct khb_dev *d, void __user *arg)
{
    struct khc_dot out = {};
    struct khb_run run = { .mode = 2, .length = { ROW_BYTES, 0 } };
    u64 start;
    int i, err;

    if (d->info.device_id != KHC_DEVICE_ID)
        return -EOPNOTSUPP;
    if (get_user(out.offset, &((struct khc_dot __user *)arg)->offset))
        return -EFAULT;
    if (!valid_range(d, out.offset, ROW_BYTES))
        return -EINVAL;
    run.offset[0] = out.offset;
    start = ktime_get_ns();
    err = khb_command(d, &run);
    out.cycles = run.cycles;
    out.bytes = run.bytes[0];
    out.checksum = run.checksum[0];
    out.status = run.status;
    if (!err) {
        out.blocks = readl(d->regs + BLOCK_COUNT);
        if (out.blocks != 20)
            err = -EIO;
        else
            for (i = 0; i < ARRAY_SIZE(out.partial); i++)
                out.partial[i] = (s32)readl(d->regs + PARTIALS + 4 * i);
    }
    out.wall_ns = ktime_get_ns() - start;
    if (copy_to_user(arg, &out, sizeof(out)))
        return -EFAULT;
    return err;
}

static long khb_quiescent(struct khb_dev *d, void __user *arg)
{
    struct khb_quiescence q = {};

    q.status = readl(d->regs + CONTROL);
    if (!(q.status & BUSY) && (q.status & DONE))
        d->pending = false;
    q.pending = d->pending;
    q.quiescent = !(q.status & BUSY) && !q.pending;
    return copy_to_user(arg, &q, sizeof(q)) ? -EFAULT : 0;
}

static long khb_ioctl(struct file *file, unsigned int cmd, unsigned long value)
{
    struct khb_dev *d = file->private_data;
    void __user *arg = (void __user *)value;
    long err;
    u64 hz;

    if (mutex_lock_interruptible(&d->lock))
        return -ERESTARTSYS;
    if (d->removing)
        err = -ENODEV;
    else if ((cmd == KHB_RUN || cmd == KHC_DOT) && !(file->f_mode & FMODE_WRITE))
        err = -EBADF;
    else if (cmd == KHB_GET_INFO)
        err = copy_to_user(arg, &d->info, sizeof(d->info)) ? -EFAULT : 0;
    else if (cmd == KHB_PL0_RATE_HZ) {
        hz = clk_get_rate(d->pl0_ref);
        err = copy_to_user(arg, &hz, sizeof(hz)) ? -EFAULT : 0;
    } else if (cmd == KHB_QUIESCENT)
        err = khb_quiescent(d, arg);
    else if (cmd == KHB_RUN)
        err = khb_run(d, arg);
    else if (cmd == KHC_DOT)
        err = khc_dot(d, arg);
    else
        err = -ENOTTY;
    mutex_unlock(&d->lock);
    return err;
}

static const struct file_operations khb_fops = {
    .owner = THIS_MODULE, .open = khb_open, .release = khb_release,
    .mmap = khb_mmap, .unlocked_ioctl = khb_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl = compat_ptr_ioctl,
#endif
    .llseek = no_llseek,
};

static void khb_disable_clk(void *ref)
{
    clk_disable_unprepare(ref);
}

static int khb_probe(struct platform_device *pdev)
{
    struct device *dev = &pdev->dev;
    struct iommu_domain *domain = iommu_get_domain_for_dev(dev);
    struct resource *res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
    struct khb_dev *d;
    int err;

    if (!res || res->start != 0xa0020000 || resource_size(res) != 0x1000 ||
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
    err = devm_add_action_or_reset(dev, khb_disable_clk, d->pl0_ref);
    if (err)
        return err;
    if (!clk_get_rate(d->pl0_ref))
        return dev_err_probe(dev, -EINVAL, "PL0 reference rate unknown\n");
    dev_info(dev, "PL0 reference clock: %lu Hz\n", clk_get_rate(d->pl0_ref));
    d->regs = devm_ioremap_resource(dev, res);
    if (IS_ERR(d->regs))
        return PTR_ERR(d->regs);
    d->info.device_id = readl(d->regs + ID);
    d->info.features = readl(d->regs + FEATURES);
    if (!((d->info.device_id == KHB_DEVICE_ID && d->info.features == 1) ||
          (d->info.device_id == KHC_DEVICE_ID && d->info.features == 3)))
        return dev_err_probe(dev, -ENODEV, "unrecognized image ID/features\n");
    if (readl(d->regs + CONTROL) & BUSY)
        return -EBUSY;
    err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(31));
    if (err) {
        dev_info(dev, "31-bit platform DMA mask refused (%d); trying 32-bit allocator mask\n", err);
        /* Some direct DMA ops require a 32-bit minimum allocator mask.
         * khb_check_dma() below still enforces the actual 31-bit address
         * window and verifies every segment before publishing the device. */
        err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
        if (err)
            return dev_err_probe(dev, err, "platform refused 32-bit DMA allocator mask\n");
    }
    d->info.abi_version = KHB_ABI_VERSION;
    d->info.buffer_bytes = buffer_mib << 20;
    d->buffer = dma_alloc_coherent(dev, d->info.buffer_bytes, &d->dma, GFP_KERNEL);
    if (!d->buffer)
        return dev_err_probe(dev, -ENOMEM, "DMA allocation failed for %u MiB\n", buffer_mib);
    err = khb_check_dma(d);
    if (err) {
        dev_err(dev, "unable to verify contiguous low-DDR DMA region: %d\n", err);
        goto free_buffer;
    }
    init_waitqueue_head(&d->clients);
    mutex_init(&d->lock);
    d->misc.minor = MISC_DYNAMIC_MINOR;
    d->misc.name = "kv260-hp-bench";
    d->misc.fops = &khb_fops;
    d->misc.parent = dev;
    d->misc.mode = 0600;
    platform_set_drvdata(pdev, d);
    err = misc_register(&d->misc);
    if (!err)
        return 0;
free_buffer:
    dma_free_coherent(dev, d->info.buffer_bytes, d->buffer, d->dma);
    return err;
}

static int khb_remove(struct platform_device *pdev)
{
    struct khb_dev *d = platform_get_drvdata(pdev);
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
        status = readl(d->regs + CONTROL);
        if (!(status & BUSY) && (!d->pending || (status & DONE)))
            break;
        dev_warn_ratelimited(d->dev, "waiting for PL DMA to quiesce before unbind\n");
        msleep(20);
    } while (1);
    mutex_unlock(&d->lock);
    dma_free_coherent(d->dev, d->info.buffer_bytes, d->buffer, d->dma);
    return 0;
}

static const struct of_device_id khb_of_match[] = {
    { .compatible = "nexus,kv260-hp-bench-1.0" }, {}
};
MODULE_DEVICE_TABLE(of, khb_of_match);
static struct platform_driver khb_driver = {
    .probe = khb_probe, .remove = khb_remove,
    .driver = { .name = "kv260-hp-bench", .of_match_table = khb_of_match },
};
module_platform_driver(khb_driver);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("KV260 checked low-DDR HP reads and Q8 row commands");
