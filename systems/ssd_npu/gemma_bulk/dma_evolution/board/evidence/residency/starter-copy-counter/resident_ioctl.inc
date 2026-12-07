/* SPDX-License-Identifier: GPL-2.0-only */
static int run_resident(struct prj4_dev *d, struct prj4_r_run *r)
{
    u32 p, base[PRJ4_WORKERS], stride;
    struct prj4_quiet quiet;
    struct prj4_job *j = &r->job;
    size_t off, n;
    u64 t;
    int err;

    if (!d->r.state.epoch || r->epoch != d->r.state.epoch) return -ESTALE;
    if (!d->r.state.sealed || d->r.poisoned) return -EPERM;
    if (j->weights || !j->activation || j->reserved || j->batch != 1 ||
        r->spin_us > PRJ4_R_MAX_SPIN_US || slot_range(r->slot, 0, &off, &n))
        return -EINVAL;
    if (catalog[r->slot].rows != j->rows || catalog[r->slot].blocks != j->blocks)
        return -EINVAL;
    if (d->ready) return -EBUSY;
    inspect(d, &quiet);
    if (!quiet.quiescent) return -EBUSY;
    partition(j);
    stride = j->blocks * 34;
    for (p = 0; p < PRJ4_WORKERS; p++) {
        const struct prj4_mem *m = &d->r.ext[r->slot/R_PER_LAYER][p];
        if (!m->cpu || off > m->bytes || n > m->bytes-off ||
            j->child[p].first != p * (j->rows/4) ||
            (size_t)j->child[p].count * stride != n)
            return -ERANGE;
        base[p] = (u32)(m->dma + off);
    }
    t = ktime_get_ns();
    if (copy_from_user(d->mem[ACT].cpu, u64_to_user_ptr(j->activation), stride))
        return -EFAULT;
    memset(d->mem[ACT].cpu+stride, 0, ALIGN(stride,16)-stride);
    j->stage_ns = ktime_get_ns()-t;
    err = launch_at(d, j, base, r->spin_us);
    if (err) {
        d->r.poisoned = true;
        return err;
    }
    d->r.state.resident_runs++;
    return 0;
}

static long resident_ioctl(struct prj4_dev *d, unsigned int cmd, void __user *arg)
{
    struct prj4_r_load l;
    struct prj4_r_run r = {};
    u64 epoch;
    int err;

    switch (cmd) {
    case PRJ4_R_STATE:
        return copy_to_user(arg, &d->r.state, sizeof(d->r.state)) ? -EFAULT : 0;
    case PRJ4_R_BEGIN:
        err = begin_resident(d);
        if (err) return err;
        if (!copy_to_user(arg, &d->r.state, sizeof(d->r.state))) return 0;
        release_resident(d);
        return -EFAULT;
    case PRJ4_R_LOAD:
        if (copy_from_user(&l, arg, sizeof(l))) return -EFAULT;
        return load_resident(d, &l);
    case PRJ4_R_SEAL:
        if (copy_from_user(&epoch, arg, sizeof(epoch))) return -EFAULT;
        err = seal_resident(d, epoch);
        if (err) return err;
        return copy_to_user(arg, &d->r.state, sizeof(d->r.state)) ? -EFAULT : 0;
    case PRJ4_R_RUN:
        if (copy_from_user(&r, arg, offsetof(struct prj4_r_run, job) +
                           offsetof(struct prj4_job, launched_mask))) return -EFAULT;
        err = run_resident(d, &r);
        r.state = d->r.state;
        if (copy_to_user(arg, &r, sizeof(r))) return -EFAULT;
        if (!err) {
            dma_rmb();
            d->reader = get_task_pid(current, PIDTYPE_PID);
            d->ready = r.job.rows * 8;
        }
        return err;
    default:
        return -ENOTTY;
    }
}
