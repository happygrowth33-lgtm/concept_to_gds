// SPDX-License-Identifier: GPL-2.0-only
/* KV260 PRG1+SPN1 private coherent DMA interface, Linux 5.15. */
#include <linux/clk.h>
#include <linux/compat.h>
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/iommu.h>
#include <linux/iopoll.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of_address.h>
#include <linux/platform_device.h>
#include <linux/scatterlist.h>
#include <linux/uaccess.h>
#include <linux/slab.h>
#include <linux/wait.h>
#include "spn1.h"
#include <linux/sched/signal.h>

enum {
    ID = 0x00, START = 0x04, STATUS = 0x08, BASE = 0x0c, LENGTH = 0x10,
    ROWS = 0x14, BATCH = 0x18, CYCLES = 0x1c, BYTES = 0x20,
    ROWS_DONE = 0x24, EMITTED = 0x28, FLAGS = 0x2c, ACT_BEATS = 0x30,
    WEIGHT_BEATS = 0x34, DMA_TAG = 0x38, OUT_BASE = 0x3c, OUT_LEN = 0x40,
    WRITE_BYTES = 0x44, B_RESPONSES = 0x48, WRITE_FAULT = 0x4c, PRG_TAG = 0x50, BLOCKS = 0x54, SPN_ID = 0x60, WEIGHT_BASE = 0x64, MODE = 0x68, BUSY = 1, DONE = 2, FAULT = 4
};
#define DMA_LIMIT (1ULL << 31)
#define OUT_CAPACITY (8U * SPN_MAX_ROWS * SPN_MAX_BATCH)
#define ACT_CAPACITY (1U << 20)
#define TIMEOUT_US 2000000

static bool verified_spn_image;
module_param(verified_spn_image, bool, 0444);
MODULE_PARM_DESC(verified_spn_image, "Operator verified the PRG1+SPN1 bitstream hash and predecessor quiescence");
static unsigned int weight_mib = 64;
module_param(weight_mib, uint, 0444);
MODULE_PARM_DESC(weight_mib, "Private weight allocation in MiB (32..128)");

struct spn_slot { u64 handle; u32 offset, rows, blocks; };
struct spn_dev {
    struct device *dev;
    void __iomem *regs;
    struct clk *pl0_ref;
    struct miscdevice misc;
    struct mutex lock;
    wait_queue_head_t clients;
    struct pid *owner;
    bool opened, removing, pending;
    void *act, *weights, *out;
    dma_addr_t act_dma, weight_dma, out_dma;
    struct spn_info info;
    struct spn_slot slots[SPN_MAX_TENSORS + 1];
    u64 next_handle;
    u32 used, nslots, ready;
};

/* Prove every allocated byte is backed by the same low DDR addresses the
 * non-snooping PL masters will issue. A CPU virtual address or IOVA alone
 * cannot establish this property. */
static int spn_check_dma(struct spn_dev *d, void *buf, dma_addr_t addr, size_t size)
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

#include "spn_file.inc"

static const struct file_operations spn_fops = {
    .owner = THIS_MODULE, .open = spn_open, .release = spn_release, .read = spn_read,
    .unlocked_ioctl = spn_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl = compat_ptr_ioctl,
#endif
    .llseek = no_llseek,
};

static void spn_disable_clk(void *ref) { clk_disable_unprepare(ref); }

static bool overlaps(dma_addr_t a, size_t alen, dma_addr_t b, size_t blen)
{
    return a < b + blen && b < a + alen;
}

static int spn_alloc(struct spn_dev *d, size_t bytes, void **vaddr, dma_addr_t *dma)
{
    *vaddr = dmam_alloc_coherent(d->dev, bytes, dma, GFP_KERNEL);
    if (!*vaddr)
        return -ENOMEM;
    return spn_check_dma(d, *vaddr, *dma, bytes);
}

static int spn_probe(struct platform_device *pdev)
{
    struct device *dev = &pdev->dev;
    struct iommu_domain *domain = iommu_get_domain_for_dev(dev);
    struct resource *res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
    struct spn_dev *d;
    int err;
    if (!verified_spn_image)
        return -ENODEV;
    if (!res || res->start != 0xa0100000 || resource_size(res) != 0x80000 ||
        weight_mib < 32 || weight_mib > 128)
        return -EINVAL;
    if (of_dma_is_coherent(dev->of_node) || (domain && domain->type != IOMMU_DOMAIN_IDENTITY))
        return -EINVAL;
    d = devm_kzalloc(dev, sizeof(*d), GFP_KERNEL);
    if (!d)
        return -ENOMEM;
    d->dev = dev;
    d->pl0_ref = devm_clk_get(dev, "pl0_ref");
    if (IS_ERR(d->pl0_ref))
        return PTR_ERR(d->pl0_ref);
    err = clk_prepare_enable(d->pl0_ref);
    if (err)
        return err;
    err = devm_add_action_or_reset(dev, spn_disable_clk, d->pl0_ref);
    if (err)
        return err;
    d->info.pl_hz = clk_get_rate(d->pl0_ref);
    if (!d->info.pl_hz)
        return -EINVAL;
    d->regs = devm_ioremap_resource(dev, res);
    if (IS_ERR(d->regs))
        return PTR_ERR(d->regs);
    if (readl(d->regs + ID) != SPN_BASE_TAG || readl(d->regs + DMA_TAG) != SPN_DMA_TAG ||
        readl(d->regs + PRG_TAG) != SPN_PRG_TAG || readl(d->regs + SPN_ID) != SPN_TAG)
        return dev_err_probe(dev, -ENODEV, "expected PFL1/DMA1/PRG1/SPN1 signatures\n");
    if (spn_busy(d))
        return -EBUSY;
    err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(31));
    if (err)
        err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
    if (err)
        return err;
    d->info.tag = SPN_TAG;
    d->info.prg_tag = SPN_PRG_TAG;
    d->info.max_tensors = SPN_MAX_TENSORS;
    d->info.activation_bytes = ACT_CAPACITY;
    d->info.output_bytes = OUT_CAPACITY;
    d->info.weight_bytes = weight_mib << 20;
    d->info.resident_bytes = d->info.weight_bytes;
    if (d->info.weight_bytes < SPN_FULL_BYTES)
        d->info.resident_bytes -= SPN_STREAM_BYTES;
    err = spn_alloc(d, d->info.weight_bytes, &d->weights, &d->weight_dma);
    if (!err)
        err = spn_alloc(d, ACT_CAPACITY, &d->act, &d->act_dma);
    if (!err)
        err = spn_alloc(d, OUT_CAPACITY, &d->out, &d->out_dma);
    if (err)
        return dev_err_probe(dev, err, "could not reserve three contiguous low-DDR ranges\n");
    if (overlaps(d->weight_dma, d->info.weight_bytes, d->act_dma, ACT_CAPACITY) ||
        overlaps(d->weight_dma, d->info.weight_bytes, d->out_dma, OUT_CAPACITY) ||
        overlaps(d->act_dma, ACT_CAPACITY, d->out_dma, OUT_CAPACITY))
        return -ERANGE;
    init_waitqueue_head(&d->clients);
    mutex_init(&d->lock);
    d->misc.minor = MISC_DYNAMIC_MINOR;
    d->misc.name = "kv260-spn";
    d->misc.fops = &spn_fops;
    d->misc.parent = dev;
    d->misc.mode = 0600;
    platform_set_drvdata(pdev, d);
    return misc_register(&d->misc);
}

static int spn_remove(struct platform_device *pdev)
{
    struct spn_dev *d = platform_get_drvdata(pdev);
    misc_deregister(&d->misc);
    mutex_lock(&d->lock);
    d->removing = true;
    mutex_unlock(&d->lock);
    wait_event(d->clients, !READ_ONCE(d->opened));
    /* devres retains the register mapping, coherent ranges and clock until
     * remove returns. A timeout cannot constitute a DMA fence. */
    while (spn_busy(d)) {
        dev_warn_ratelimited(d->dev, "waiting for SPN1 DMA drain\n");
        msleep(20);
    }
    writel(0, d->regs + MODE);
    return 0;
}
static const struct of_device_id spn_of_match[] = {
    { .compatible = "nexus,kv260-prefill-1.0" }, {}
};
MODULE_DEVICE_TABLE(of, spn_of_match);
static struct platform_driver spn_driver = {
    .probe = spn_probe, .remove = spn_remove,
    .driver = { .name = "kv260-spn", .of_match_table = spn_of_match },
};
module_platform_driver(spn_driver);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("KV260 split projection private weight bank");
