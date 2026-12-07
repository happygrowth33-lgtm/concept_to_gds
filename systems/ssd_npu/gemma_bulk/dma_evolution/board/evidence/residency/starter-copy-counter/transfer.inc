// SPDX-License-Identifier: GPL-2.0-only
static int stage(struct prj4_dev *d, struct prj4_job *j)
{
    u32 p, stride = j->blocks * 34;
    void __user *weight = u64_to_user_ptr(j->weights);

    if (!access_ok(weight, j->rows * stride) ||
        copy_from_user(d->mem[ACT].cpu, u64_to_user_ptr(j->activation), stride))
        return -EFAULT;
    memset(d->mem[ACT].cpu + stride, 0, ALIGN(stride, 16) - stride);
    for (p = 0; p < PRJ4_WORKERS; p++) {
        const struct prj4_child *c = &j->child[p];
        void *dst = d->mem[WEIGHT0 + p].cpu;
        u32 size = c->count * stride;

        if (!size)
            continue;
        if (copy_weight_from_user(d, dst, weight + c->first * stride, size))
            return -EFAULT;
        memset(dst + size, 0, ALIGN(size, 16) - size);
    }
    return 0;
}

static int submit(struct prj4_dev *d, void __user *arg)
{
    struct prj4_job j = {};
    struct prj4_quiet q;
    u64 start;
    int err;

    if (d->ready)
        return -EBUSY;
    if (copy_from_user(&j, arg, offsetof(struct prj4_job, launched_mask)))
        return -EFAULT;
    if (!valid_shape(&j) || j.reserved || !j.weights || !j.activation)
        return -EINVAL;
    inspect(d, &q);
    if (!q.quiescent)
        return -EBUSY;
    partition(&j);
    start = ktime_get_ns();
    err = stage(d, &j);
    j.stage_ns = ktime_get_ns() - start;
    if (!err)
        err = launch(d, &j);
    if (copy_to_user(arg, &j, sizeof(j)))
        return -EFAULT;
    if (!err) {
        dma_rmb();
        d->reader = get_task_pid(current, PIDTYPE_PID);
        d->ready = j.rows * 8;
    }
    return err;
}

static void discard_output(struct prj4_dev *d)
{
    d->ready = 0;
    put_pid(d->reader);
    d->reader = NULL;
}

static ssize_t prj4_read(struct file *f, char __user *dst, size_t len, loff_t *pos)
{
    struct prj4_dev *d = f->private_data;
    ssize_t ret;

    mutex_lock(&d->lock);
    if (d->removing)
        ret = -ENODEV;
    else if (d->owner != task_tgid(current))
        ret = -EPERM;
    else if (!d->ready)
        ret = -ENODATA;
    else if (d->reader != task_pid(current))
        ret = -EPERM;
    else {
        ret = len != d->ready ? -EMSGSIZE : (ssize_t)len;
        if (ret > 0 && copy_to_user(dst, d->mem[OUTPUT].cpu, len))
            ret = -EFAULT;
        discard_output(d);
    }
    mutex_unlock(&d->lock);
    return ret;
}

