// SPDX-License-Identifier: GPL-2.0-only
static bool spn_drained(u32 status)
{
    return !(status & BUSY) && (status & (DONE | FAULT));
}

static bool spn_busy(struct spn_dev *d)
{
    u32 status = readl(d->regs + STATUS);
    if (spn_drained(status))
        d->pending = false;
    return (status & BUSY) || d->pending;
}

#include "spn_command.inc"

static int spn_open(struct inode *inode, struct file *file)
{
    struct spn_dev *d = container_of(file->private_data, struct spn_dev, misc);
    int err = 0;
    mutex_lock(&d->lock);
    if (d->removing)
        err = -ENODEV;
    else if (d->opened || ((file->f_mode & FMODE_WRITE) && spn_busy(d)))
        err = -EBUSY;
    else {
        file->private_data = d;
        d->owner = get_task_pid(current, PIDTYPE_TGID);
        d->opened = true;
    }
    mutex_unlock(&d->lock);
    return err;
}

static int spn_release(struct inode *inode, struct file *file)
{
    struct spn_dev *d = file->private_data;
    mutex_lock(&d->lock);
    memset(d->slots, 0, sizeof(d->slots));
    d->nslots = d->used = d->ready = 0;
    put_pid(d->owner);
    d->owner = NULL;
    d->opened = false;
    wake_up_all(&d->clients);
    mutex_unlock(&d->lock);
    return 0;
}

static ssize_t spn_read(struct file *file, char __user *dest, size_t len, loff_t *pos)
{
    struct spn_dev *d = file->private_data;
    ssize_t ret;
    if (mutex_lock_interruptible(&d->lock))
        return -ERESTARTSYS;
    if (d->removing)
        ret = -ENODEV;
    else if (d->owner != task_tgid(current) || !(file->f_mode & FMODE_WRITE))
        ret = -EPERM;
    else if (!d->ready)
        ret = -ENODATA;
    else {
        ret = d->ready;
        d->ready = 0;
        if (len != (size_t)ret)
            ret = -EMSGSIZE;
        else if (copy_to_user(dest, d->out, len))
            ret = -EFAULT;
    }
    mutex_unlock(&d->lock);
    return ret;
}

static long spn_ioctl(struct file *file, unsigned int cmd, unsigned long value)
{
    struct spn_dev *d = file->private_data;
    void __user *arg = (void __user *)value;
    long err;
    if (mutex_lock_interruptible(&d->lock))
        return -ERESTARTSYS;
    if (d->removing)
        err = -ENODEV;
    else if (d->owner != task_tgid(current))
        err = -EPERM;
    else if (cmd == SPN_INFO)
        err = copy_to_user(arg, &d->info, sizeof(d->info)) ? -EFAULT : 0;
    else if (cmd == SPN_QUIET) {
        struct spn_quiet q = {};
        q.status = readl(d->regs + STATUS);
        if (spn_drained(q.status))
            d->pending = false;
        q.pending = d->pending;
        q.quiescent = !(q.status & BUSY) && !q.pending;
        err = copy_to_user(arg, &q, sizeof(q)) ? -EFAULT : 0;
    } else if (cmd != SPN_LOAD && cmd != SPN_SUBMIT)
        err = -ENOTTY;
    else if (!(file->f_mode & FMODE_WRITE))
        err = -EBADF;
    else {
        d->ready = 0;
        if (spn_busy(d))
            err = -EBUSY;
        else
            err = cmd == SPN_LOAD ? spn_load_weight(d, arg) : spn_command(d, arg);
    }
    mutex_unlock(&d->lock);
    return err;
}
