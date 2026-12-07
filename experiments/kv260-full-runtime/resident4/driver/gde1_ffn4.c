// SPDX-License-Identifier: GPL-2.0-only
#include <crypto/sha2.h>
#include <linux/capability.h>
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
#include <linux/slab.h>
#include <linux/sizes.h>
#include <linux/uaccess.h>
#include "gde1_ffn4.h"
#include "geometry.h"

#define GDE_TIMEOUT_NS (30ULL * NSEC_PER_SEC)
struct gde_mem { void *cpu; dma_addr_t dma; u32 filled; };
struct gde_dev {
    struct device *dev;
    struct miscdevice misc;
    struct mutex lock;
    wait_queue_head_t clients;
    struct pid *owner;
    struct clk *clk;
    void __iomem *regs;
    struct gde_mem mem[GD4_ARENAS];
    u8 geometry[SHA256_DIGEST_SIZE], rom[SHA256_DIGEST_SIZE];
    bool removing, approved, opened, sealed, poison, active;
    bool pending, observed, feedback, eog;
    u32 last_epoch, loaded, next_pos, last_token, issued_before, retired_before;
};
static inline u32 rd(struct gde_dev *d, u32 reg) { return readl(d->regs + reg); }
static inline void wr(struct gde_dev *d, u32 reg, u32 v) { writel(v, d->regs + reg); }
#include "command.inc"

#include "approval.inc"

/* A physical release must independently identify the verified firmware programmed
 * by the trusted loader and bind the same digest to its immutable DT overlay.
 * No four-port bitstream exists yet, so release.h is empty. No software override exists. */
static const char *overlay_string(struct gde_dev *d, const char *property)
{
    const char *value;

    return of_property_read_string(d->dev->of_node, property, &value) ? NULL : value;
}

static bool approved_firmware(struct gde_dev *d)
{
    return release_match(rd(d, PROFILE), overlay_string(d, "nexus,bitstream-sha256"),
                         overlay_string(d, "nexus,rom-sha256"),
                         overlay_string(d, "nexus,geometry-sha256"));
}

static void free_memory(struct gde_dev *d)
{
    u32 i;

    for (i = 0; i < GD4_ARENAS; i++) {
        struct gde_mem *m = &d->mem[i];

        if (m->cpu)
            dma_free_coherent(d->dev, PAGE_ALIGN(arena_size[i]), m->cpu, m->dma);
        memset(m, 0, sizeof(*m));
    }
    d->loaded = 0;
}

static int reserve_one(struct gde_dev *d, u32 i)
{
    struct gde_mem *m = &d->mem[i];
    size_t size = PAGE_ALIGN(arena_size[i]);
    struct sg_table sgt;
    struct scatterlist *sg;
    u64 covered = 0, limit = BIT_ULL(31);
    u32 j;
    int k, err;

    m->cpu = dma_alloc_coherent(d->dev, size, &m->dma, GFP_KERNEL);
    if (!m->cpu)
        return -ENOMEM;
    if (!m->dma || (m->dma & 15) || m->dma >= limit || size > limit - m->dma)
        return -ERANGE;
    for (j = 0; j < GD4_ARENAS; j++)
        if (j != i && d->mem[j].cpu &&
            m->dma < d->mem[j].dma + PAGE_ALIGN(arena_size[j]) &&
            d->mem[j].dma < m->dma + size)
            return -ERANGE;
    err = dma_get_sgtable(d->dev, &sgt, m->cpu, m->dma, size);
    if (err)
        return err;
    for_each_sg(sgt.sgl, sg, sgt.orig_nents, k) {
        if (!sg->length || sg->length > size - covered ||
            sg_phys(sg) != (u64)m->dma + covered)
            break;
        covered += sg->length;
    }
    err = k == sgt.orig_nents && covered == size ? 0 : -ERANGE;
    sg_free_table(&sgt);
    return err;
}
static int ensure_memory(struct gde_dev *d)
{
    u32 i, n;
    int err;

    if (d->mem[0].cpu)
        return 0;
    for (n = 0; n < GD4_ARENAS; n++) {
        i = reserve_order[n];
        err = reserve_one(d, i);
        if (err) {
            free_memory(d);
            return err;
        }
        if (!arena_sha[i])
            memset(d->mem[i].cpu, 0, arena_size[i]);
    }
    return 0;
}

static int verify_digest(const void *src, u32 bytes, const char *expected)
{
    u8 digest[SHA256_DIGEST_SIZE], pinned[SHA256_DIGEST_SIZE];
    struct sha256_state state;

    if (hex2bin(pinned, expected, sizeof(pinned)))
        return -EINVAL;
    sha256_init(&state);
    while (bytes) {
        u32 chunk = min_t(u32, bytes, SZ_64K);

        sha256_update(&state, src, chunk);
        src += chunk;
        bytes -= chunk;
        cond_resched();
    }
    sha256_final(&state, digest);
    return memcmp(pinned, digest, sizeof(digest)) ? -EBADMSG : 0;
}
#include "staging.inc"

static long gde_ioctl(struct file *file, unsigned int cmd, unsigned long value)
{
    struct gde_dev *d = file->private_data;
    void __user *arg = (void __user *)value;
    struct gd4_info i;
    struct gd4_quiet q;
    struct gd4_begin b;
    struct gd4_token t;
    struct gd4_load l;
    int err;

    if (mutex_lock_interruptible(&d->lock))
        return -ERESTARTSYS;
    if (d->removing)
        err = -ENODEV;
    else if (d->owner != task_tgid(current))
        err = -EPERM;
    else if (cmd == GD4_INFO) {
        get_info(d, &i);
        err = copy_to_user(arg, &i, sizeof(i)) ? -EFAULT : 0;
    } else if (cmd == GD4_QUIET) {
        quiet(d, &q);
        err = copy_to_user(arg, &q, sizeof(q)) ? -EFAULT : 0;
    } else if (cmd != GD4_LOAD && cmd != GD4_BEGIN && cmd != GD4_TOKEN)
        err = -ENOTTY;
    else if (!(file->f_mode & FMODE_WRITE) || !capable(CAP_SYS_RAWIO))
        err = -EPERM;
    else if (cmd == GD4_LOAD)
        err = copy_from_user(&l, arg, sizeof(l)) ? -EFAULT : load_chunk(d, &l);
    else if (cmd == GD4_BEGIN) {
        if (copy_from_user(&b, arg, sizeof(b)))
            err = -EFAULT;
        else if (b.reserved)
            err = -EINVAL;
        else {
            err = command(d, true, b.epoch, 0, 0, 0, &b.result);
            if (!err && copy_to_user(arg, &b, sizeof(b))) {
                d->poison = true;
                err = -EFAULT;
            }
        }
    } else if (copy_from_user(&t, arg, sizeof(t)))
        err = -EFAULT;
    else {
        err = command(d, false, t.epoch, t.id, t.pos, t.gather, &t.result);
        if (!err && copy_to_user(arg, &t, sizeof(t))) {
            d->poison = true;
            err = -EFAULT;
        }
    }
    mutex_unlock(&d->lock);
    return err;
}

static int gde_open(struct inode *inode, struct file *file)
{
    struct gde_dev *d = container_of(file->private_data, struct gde_dev, misc);
    struct gd4_quiet q;
    int err = 0;

    mutex_lock(&d->lock);
    if (d->removing)
        err = -ENODEV;
    else if (d->opened)
        err = -EBUSY;
    else {
        quiet(d, &q);
        if ((file->f_mode & FMODE_WRITE) && !q.quiescent)
            err = -EBUSY;
        else {
            if (q.quiescent)
                free_memory(d);
            d->opened = true;
            d->poison = d->sealed = d->active = false;
            d->feedback = d->eog = false;
            d->owner = get_task_pid(current, PIDTYPE_TGID);
            file->private_data = d;
        }
    }
    mutex_unlock(&d->lock);
    return err;
}

static int gde_release(struct inode *inode, struct file *file)
{
    struct gde_dev *d = file->private_data;
    struct gd4_quiet q;

    mutex_lock(&d->lock);
    quiet(d, &q);
    if (q.quiescent)
        free_memory(d);
    d->opened = false;
    put_pid(d->owner);
    d->owner = NULL;
    wake_up_all(&d->clients);
    mutex_unlock(&d->lock);
    return 0;
}
static const struct file_operations gde_fops = {
    .owner=THIS_MODULE, .open=gde_open, .release=gde_release,
    .unlocked_ioctl=gde_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl=compat_ptr_ioctl,
#endif
    .llseek=no_llseek,
};
static void disable_clock(void *clock) { clk_disable_unprepare(clock); }

static int gde_probe(struct platform_device *pdev)
{
    struct device *dev = &pdev->dev;
    struct iommu_domain *dom = iommu_get_domain_for_dev(dev);
    struct resource *r = platform_get_resource(pdev, IORESOURCE_MEM, 0);
    struct of_phandle_args clk_spec;
    struct gd4_quiet q;
    struct gde_dev *d;
    int err;

    if (!of_device_is_compatible(dev->of_node, GD4_COMPATIBLE) ||
        !r || resource_size(r) != SZ_64K || r->start != 0xa0800000 ||
        platform_get_resource(pdev, IORESOURCE_MEM, 1) || of_dma_is_coherent(dev->of_node) ||
        (dom && dom->type != IOMMU_DOMAIN_IDENTITY))
        return -ENODEV;
    if (of_property_match_string(dev->of_node, "clock-names", "pl0_ref") != 0)
        return -EINVAL;
    err = of_parse_phandle_with_args(dev->of_node, "clocks", "#clock-cells", 0, &clk_spec);
    if (err)
        return err;
    of_node_put(clk_spec.np);
    if (clk_spec.args_count != 1 || clk_spec.args[0] != 71)
        return -EINVAL;
    d = devm_kzalloc(dev, sizeof(*d), GFP_KERNEL);
    if (!d)
        return -ENOMEM;
    d->dev = dev;
    if (hex2bin(d->geometry, GD4_GEOMETRY_SHA256, sizeof(d->geometry)) ||
        hex2bin(d->rom, GD4_ROM_SHA256, sizeof(d->rom)))
        return -EINVAL;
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
        return -ENODEV;
    d->regs = devm_ioremap_resource(dev, r);
    if (IS_ERR(d->regs))
        return PTR_ERR(d->regs);
    if (rd(d, ID) != GD4_HW_ID)
        return -ENODEV;
    quiet(d, &q);
    if (!q.quiescent)
        return -EBUSY;
    d->approved = approved_firmware(d);
    err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(31));
    if (err)
        err = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
    if (err)
        return err;
    mutex_init(&d->lock);
    init_waitqueue_head(&d->clients);
    d->misc.minor = MISC_DYNAMIC_MINOR;
    d->misc.name = GD4_NAME;
    d->misc.mode = 0600;
    d->misc.parent = dev;
    d->misc.fops = &gde_fops;
    platform_set_drvdata(pdev,d);
    return misc_register(&d->misc);
}
static int gde_remove(struct platform_device *pdev)
{
    struct gde_dev *d = platform_get_drvdata(pdev);
    struct gd4_quiet q;

    misc_deregister(&d->misc);
    mutex_lock(&d->lock);
    d->removing = true;
    mutex_unlock(&d->lock);
    wait_event(d->clients, !READ_ONCE(d->opened));
    for (;;) {
        quiet(d, &q);
        if (q.quiescent)
            break;
        dev_warn_ratelimited(d->dev, "waiting for resident engine and DMA fence\n");
        msleep(20);
    }
    free_memory(d);
    return 0;
}
static const struct of_device_id gde_match[] = {
    { .compatible=GD4_COMPATIBLE }, {}
};
MODULE_DEVICE_TABLE(of, gde_match);
static struct platform_driver gde_driver = {
    .probe=gde_probe, .remove=gde_remove,
    .driver={ .name=GD4_NAME, .of_match_table=gde_match },
};
module_platform_driver(gde_driver);
MODULE_INFO(gd4_geometry, GD4_GEOMETRY_SHA256);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("KV260 resident Gemma decoder, four-port in-place FFN package (gde1-ffn4)");
