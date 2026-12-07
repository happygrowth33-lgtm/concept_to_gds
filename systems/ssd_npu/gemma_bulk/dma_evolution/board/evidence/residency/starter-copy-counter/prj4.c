// SPDX-License-Identifier: GPL-2.0-only
#include <linux/clk.h>
#include <linux/compat.h>
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/iommu.h>
#include <linux/ktime.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of_address.h>
#include <linux/platform_device.h>
#include <linux/scatterlist.h>
#include <linux/sched/signal.h>
#include <linux/uaccess.h>
#include <crypto/sha2.h>
#include "prj4_resident.h"

#define R_PER_LAYER 7U
#define R_LAYERS (PRJ4_R_SLOTS / R_PER_LAYER)

enum { ACT, OUTPUT, WEIGHT0, NUM_MEM = WEIGHT0 + PRJ4_WORKERS };
#define PRJ4_DEADLINE_NS (2ULL * NSEC_PER_SEC)
struct prj4_mem { void *cpu; dma_addr_t dma; size_t bytes; };
struct prj4_residency {
    struct prj4_r_state state;
    struct prj4_mem ext[R_LAYERS][PRJ4_WORKERS];
    bool loaded[PRJ4_R_SLOTS], poisoned;
};
struct prj4_dev {
    struct device *dev;
    struct miscdevice misc;
    struct clk *clk;
    void __iomem *regs[PRJ4_WORKERS];
    struct prj4_mem mem[NUM_MEM];
    struct mutex lock;
    wait_queue_head_t clients;
    struct pid *owner, *reader;
    bool opened, removing;
    u32 pending, ready;
    struct prj4_residency r;
    u64 weight_copy_total;
};
static inline void reg_write(struct prj4_dev *d, u32 p, u32 reg, u32 value)
{
    writel(value, d->regs[p] + reg);
}
static inline u32 reg_read(struct prj4_dev *d, u32 p, u32 reg)
{
    return readl(d->regs[p] + reg);
}
#include "command.inc"

static int validate_extent(struct prj4_dev *d, struct prj4_mem *m)
{
    struct sg_table sgt;
    struct scatterlist *sg;
    u64 covered = 0, limit = BIT_ULL(31);
    size_t size = m->bytes;
    int err, n;
    if ((m->dma & 15) || m->dma >= limit || size > limit - m->dma)
        return -ERANGE;
    err = dma_get_sgtable(d->dev, &sgt, m->cpu, m->dma, size);
    if (err)
        return err;
    for_each_sg(sgt.sgl, sg, sgt.orig_nents, n) {
        if (!sg->length || sg->length > size - covered ||
            sg_phys(sg) != (u64)m->dma + covered)
            break;
        covered += sg->length;
    }
    err = n == sgt.orig_nents && covered == size ? 0 : -ERANGE;
    sg_free_table(&sgt);
    return err;
}


static bool overlaps(const struct prj4_mem *a, const struct prj4_mem *b)
{
    return a->cpu && b->cpu && a->dma < b->dma + b->bytes && b->dma < a->dma + a->bytes;
}

static int reserve_mem(struct prj4_dev *d, unsigned int i, size_t size)
{
    struct prj4_mem *m = &d->mem[i];
    unsigned int k;
    int err;
    m->bytes = PAGE_ALIGN(size);
    m->cpu = dmam_alloc_coherent(d->dev, m->bytes, &m->dma, GFP_KERNEL);
    if (!m->cpu) return -ENOMEM;
    err = validate_extent(d, m);
    if (err) return err;
    for (k = 0; k < i; k++)
        if (overlaps(m, &d->mem[k])) return -ERANGE;
    return 0;
}

static int alloc_extent(struct prj4_dev *d, unsigned int g, unsigned int p, size_t size)
{
    struct prj4_mem *m = &d->r.ext[g][p];
    unsigned int i, j;
    int err;
    m->bytes = PAGE_ALIGN(size);
    m->cpu = dma_alloc_coherent(d->dev, m->bytes, &m->dma, GFP_KERNEL);
    if (!m->cpu) return -ENOMEM;
    err = validate_extent(d, m);
    if (err) return err;
    for (i = 0; i < NUM_MEM; i++)
        if (overlaps(m, &d->mem[i])) return -ERANGE;
    for (i = 0; i <= g; i++)
        for (j = 0; j < PRJ4_WORKERS; j++) {
            struct prj4_mem *other = &d->r.ext[i][j];
            if (other != m && overlaps(m, other)) return -ERANGE;
        }
    return 0;
}

static void free_extent(struct prj4_dev *d, struct prj4_mem *m)
{
    if (m->cpu) dma_free_coherent(d->dev, m->bytes, m->cpu, m->dma);
    memset(m, 0, sizeof(*m));
}

static u64 next_epoch(void)
{
    static atomic64_t sequence = ATOMIC64_INIT(0);
    return atomic64_inc_return(&sequence);
}

#include "copy_weight.inc"
#include "transfer.inc"
#include "resident.inc"
#include "resident_ioctl.inc"

static long prj4_ioctl(struct file *f, unsigned int cmd, unsigned long value)
{
    struct prj4_dev *d = f->private_data;
    void __user *arg = (void __user *)value;
    struct prj4_info info = { .abi=PRJ4_ABI, .workers=4, .max_rows=4096,
                               .leaf_cap=PRJ4_LEAF_CAP };
    struct prj4_quiet q;
    long ret;

    if (mutex_lock_interruptible(&d->lock))
        return -ERESTARTSYS;
    if (d->removing)
        ret = -ENODEV;
    else if (d->owner != task_tgid(current))
        ret = -EPERM;
    else if (cmd == PRJ4_INFO) {
        info.pl_hz = clk_get_rate(d->clk);
        ret = copy_to_user(arg, &info, sizeof(info)) ? -EFAULT : 0;
    } else if (cmd == PRJ4_QUIET) {
        inspect(d, &q);
        ret = copy_to_user(arg, &q, sizeof(q)) ? -EFAULT : 0;
    } else if (cmd == PRJ4_GET_COPY_TOTAL) {
        ret = copy_to_user(arg, &d->weight_copy_total, sizeof(d->weight_copy_total)) ? -EFAULT : 0;
    } else if (cmd == PRJ4_R_STATE || cmd == PRJ4_R_BEGIN || cmd == PRJ4_R_LOAD ||
               cmd == PRJ4_R_SEAL || cmd == PRJ4_R_RUN) {
        ret = (f->f_mode & (FMODE_READ | FMODE_WRITE)) == (FMODE_READ | FMODE_WRITE)
            ? resident_ioctl(d, cmd, arg) : -EBADF;
    } else if (cmd != PRJ4_SUBMIT)
        ret = -ENOTTY;
    else if ((f->f_mode & (FMODE_READ | FMODE_WRITE)) != (FMODE_READ | FMODE_WRITE))
        ret = -EBADF;
    else if (d->r.state.epoch)
        ret = -EPERM;
    else
        ret = submit(d, arg);
    mutex_unlock(&d->lock);
    return ret;
}

static int prj4_open(struct inode *inode, struct file *f)
{
    struct prj4_dev *d = container_of(f->private_data, struct prj4_dev, misc);
    struct prj4_quiet q;
    int ret = 0;

    mutex_lock(&d->lock);
    if (d->removing)
        ret = -ENODEV;
    else if (d->opened)
        ret = -EBUSY;
    else {
        inspect(d, &q);
        if (!q.quiescent && (f->f_mode & FMODE_WRITE))
            ret = -EBUSY;
        else {
            if (q.quiescent && d->r.state.epoch)
                release_resident(d);
            d->weight_copy_total = 0;
            f->private_data = d;
            d->owner = get_task_pid(current, PIDTYPE_TGID);
            d->opened = true;
        }
    }
    mutex_unlock(&d->lock);
    return ret;
}

static int prj4_release(struct inode *inode, struct file *f)
{
    struct prj4_dev *d = f->private_data;

    mutex_lock(&d->lock);
    discard_output(d);
    if (d->r.state.epoch && !d->pending)
        release_resident(d);
    put_pid(d->owner);
    d->owner = NULL;
    d->opened = false;
    wake_up_all(&d->clients);
    mutex_unlock(&d->lock);
    return 0;
}
static const struct file_operations prj4_fops = {
    .owner=THIS_MODULE, .open=prj4_open, .release=prj4_release, .read=prj4_read,
    .unlocked_ioctl=prj4_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl=compat_ptr_ioctl,
#endif
    .llseek=no_llseek,
};

static void disable_clock(void *clk)
{
    clk_disable_unprepare(clk);
}

static int prj4_probe(struct platform_device *pdev)
{
    static const char *const names[] = {"worker0", "worker1", "worker2", "worker3"};
    struct device *dev = &pdev->dev;
    struct iommu_domain *domain = iommu_get_domain_for_dev(dev);
    struct of_phandle_args clock_spec;
    struct prj4_dev *d;
    int err, p;

    if (!of_device_is_compatible(dev->of_node, "nexus,kv260-projection4-1.0") ||
        of_dma_is_coherent(dev->of_node) || (domain && domain->type != IOMMU_DOMAIN_IDENTITY))
        return -ENODEV;
    if (of_property_count_strings(dev->of_node, "reg-names") != PRJ4_WORKERS ||
        platform_get_resource(pdev, IORESOURCE_MEM, PRJ4_WORKERS))
        return -EINVAL;
    if (of_property_match_string(dev->of_node, "clock-names", "pl0_ref") != 0)
        return -EINVAL;
    err = of_parse_phandle_with_args(dev->of_node, "clocks", "#clock-cells", 0, &clock_spec);
    if (err)
        return err;
    of_node_put(clock_spec.np);
    if (clock_spec.args_count != 1 || clock_spec.args[0] != 71)
        return -EINVAL;
    d = devm_kzalloc(dev, sizeof(*d), GFP_KERNEL);
    if (!d)
        return -ENOMEM;
    d->dev = dev;
    d->clk = devm_clk_get(dev, "pl0_ref");
    if (IS_ERR(d->clk))
        return PTR_ERR(d->clk);
    err = clk_prepare_enable(d->clk);
    if (err)
        return err;
    err = devm_add_action_or_reset(dev, disable_clock, d->clk);
    if (err)
        return err;
    if (!clk_get_rate(d->clk))
        return -EINVAL;
    for (p = 0; p < PRJ4_WORKERS; p++) {
        struct resource *r = platform_get_resource_byname(pdev, IORESOURCE_MEM, names[p]);

        if (!r || r->start != 0xa0100000ull + 0x80000ull * p || resource_size(r) != 0x80000)
            return -EINVAL;
        d->regs[p] = devm_ioremap_resource(dev, r);
        if (IS_ERR(d->regs[p]))
            return PTR_ERR(d->regs[p]);
        if (reg_read(d, p, ID) != 0x50464c31 || reg_read(d, p, DMA_CAP) != 0x444d4101 ||
            reg_read(d, p, PRG_CAP) != 0x50524701 || reg_read(d, p, SPN_CAP) != 0x53504e01 ||
            reg_read(d, p, LEAF_CAP) != PRJ4_LEAF_CAP)
            return dev_err_probe(dev, -ENODEV, "worker %d capability mismatch\n", p);
        if (reg_read(d, p, STATUS) & BUSY)
            return -EBUSY;
    }
    err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(31));
    if (err)
        err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
    if (err)
        return err;
    for (p = 0; p < NUM_MEM; p++) {
        size_t bytes = p == ACT ? 34 * 64 : p == OUTPUT ? 4096 * 8 : 1024 * 34 * 64;

        err = reserve_mem(d, p, bytes);
        if (err)
            return dev_err_probe(dev, err, "low-DDR buffer %d allocation or validation failed\n", p);
    }
    init_waitqueue_head(&d->clients);
    mutex_init(&d->lock);
    d->misc.minor = MISC_DYNAMIC_MINOR;
    d->misc.name = "kv260-projection4";
    d->misc.fops = &prj4_fops;
    d->misc.parent = dev;
    d->misc.mode = 0600;
    platform_set_drvdata(pdev, d);
    return misc_register(&d->misc);
}

static int prj4_remove(struct platform_device *pdev)
{
    struct prj4_dev *d = platform_get_drvdata(pdev);
    struct prj4_quiet q;

    misc_deregister(&d->misc);
    mutex_lock(&d->lock);
    d->removing = true;
    mutex_unlock(&d->lock);
    wait_event(d->clients, !READ_ONCE(d->opened));
    /* devres pins every allocation, MMIO map and clock until remove returns. */
    for (;;) {
        inspect(d, &q);
        if (q.quiescent)
            break;
        dev_warn_ratelimited(d->dev, "waiting for projection DMA drain, pending %#x\n", d->pending);
        msleep(20);
    }
    release_resident(d);
    return 0;
}

static const struct of_device_id prj4_of[] = {
    { .compatible = "nexus,kv260-projection4-1.0" }, {}
};
MODULE_DEVICE_TABLE(of, prj4_of);
static struct platform_driver prj4_driver = {
    .probe=prj4_probe, .remove=prj4_remove,
    .driver={ .name="kv260-projection4", .of_match_table=prj4_of },
};
module_platform_driver(prj4_driver);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("KV260 four-port B1 split projection collective");
