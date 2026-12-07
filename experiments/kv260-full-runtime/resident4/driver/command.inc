// SPDX-License-Identifier: GPL-2.0-only
/* The device mutex serializes status snapshots, writes and DMA lifecycle. */
enum {
    ID=0x00, DOORBELL=0x04, STATUS=0x08, EPOCH=0x0c, TOKEN_ID=0x10, POS=0x14,
    GATHER=0x18, ARENA_BASE=0x20, RESULT_ID=0x40, ISSUED=0x44, RETIRED=0x48,
    STALE=0x4c, CYCLES=0x50, PC=0x54, CONTEXT=0x58, SCRATCH_BYTES=0x5c,
    CACHE_BYTES=0x60, ROPE_BYTES=0x64, PROFILE=0x68, WARM_COUNT=0x6c,
    GATHER_COUNT=0x70, OPS=0x74, STUBS=0x78, FENCE=0x7c,
    BUSY=1, DONE=2, ERROR=4, HAS_TOKEN=8, BEGIN_RESPONSE=16,
    DRAINED=1, PUBLISHED=2
};
static void get_info(struct gde_dev *d, struct gd4_info *i)
{
    memset(i, 0, sizeof(*i));
    i->abi = GD4_ABI;
    i->id = rd(d, ID);
    i->profile = rd(d, PROFILE);
    i->op_mask = rd(d, OPS);
    i->stub_mask = rd(d, STUBS);
    i->context = rd(d, CONTEXT);
    i->scratch_bytes = rd(d, SCRATCH_BYTES);
    i->cache_bytes = rd(d, CACHE_BYTES);
    i->rope_bytes = rd(d, ROPE_BYTES);
    i->warmup_retire = rd(d, WARM_COUNT);
    i->gather_retire = rd(d, GATHER_COUNT);
    i->required_ops = i->profile == NATIVE_2048 ? NATIVE_OPS : 0;
    i->immutable_mask = IMMUTABLE_MASK;
    i->loaded_mask = d->loaded;
    i->load_max = GD4_LOAD_MAX;
    memcpy(i->arena_bytes, arena_size, sizeof(arena_size));
    i->approved = d->approved;
    memcpy(i->geometry_sha256, d->geometry, sizeof(i->geometry_sha256));
    memcpy(i->rom_sha256, d->rom, sizeof(i->rom_sha256));
    i->executable = d->approved && i->id == GD4_HW_ID && i->profile == NATIVE_2048 &&
        i->context == GD4_CONTEXT && i->scratch_bytes == arena_size[3] &&
        i->cache_bytes == arena_size[4] && i->rope_bytes == arena_size[5] &&
        i->op_mask == NATIVE_OPS && !i->stub_mask &&
        i->warmup_retire == NATIVE_WARMUP && i->gather_retire == NATIVE_GATHER;
}

static void quiet(struct gde_dev *d, struct gd4_quiet *q)
{
    if (d->pending && (rd(d, ISSUED) != d->issued_before ||
                       rd(d, RETIRED) != d->retired_before))
        d->observed = true;
    q->status = rd(d, STATUS);
    q->fence = rd(d, FENCE);
    if (d->pending) {
        if (q->status & BUSY)
            d->observed = true;
        if (d->observed && !(q->status & BUSY) && (q->status & DONE) &&
            q->fence == (DRAINED | PUBLISHED))
            d->pending = false;
    }
    q->pending = d->pending;
    q->quiescent = !q->pending && !(q->status & BUSY) &&
        !(q->fence & ~(DRAINED | PUBLISHED)) && (q->fence & DRAINED);
}

static int command(struct gde_dev *d, bool begin, u32 epoch, u32 token,
                   u32 pos, u32 gather, struct gd4_result *r)
{
    struct gd4_info info;
    struct gd4_quiet q;
    u32 stale_before, expected, n;
    u64 start;

    memset(r, 0, sizeof(*r));
    get_info(d, &info);
    if (!info.executable)
        return -EOPNOTSUPP;
    if (d->poison)
        return -EIO;
    quiet(d, &q);
    if (!q.quiescent)
        return -EBUSY;
    if (!epoch || epoch > 65535 || d->loaded != IMMUTABLE_MASK)
        return -EINVAL;
    if (begin) {
        if ((d->sealed && epoch <= d->last_epoch) || epoch == d->last_epoch ||
            epoch == rd(d, EPOCH))
            return -ESTALE;
    } else if (!d->active || epoch != d->last_epoch || pos != d->next_pos ||
               pos >= info.context || token >= GD4_VOCAB || gather > 1 ||
               d->eog || (d->feedback && (!gather || token != d->last_token))) {
        return -EINVAL;
    }
    if (begin) {
        for (n = 0; n < GD4_ARENAS; n++)
            wr(d, ARENA_BASE + 4*n, d->mem[n].dma);
        wr(d, EPOCH, epoch);
        for (n = 0; n < GD4_ARENAS; n++)
            if (rd(d, ARENA_BASE + 4*n) != d->mem[n].dma)
                return -EIO;
        if (rd(d, EPOCH) != epoch)
            return -EIO;
        d->sealed = true;
        d->last_epoch = epoch; /* consume even if the command times out */
    } else {
        wr(d, TOKEN_ID, token);
        wr(d, POS, pos);
        wr(d, GATHER, gather);
        if (rd(d, EPOCH) != epoch || rd(d, TOKEN_ID) != token ||
            rd(d, POS) != pos || rd(d, GATHER) != gather)
            return -EIO;
    }
    expected = begin ? 1 : gather ? info.gather_retire : info.warmup_retire;
    d->issued_before = rd(d, ISSUED);
    d->retired_before = rd(d, RETIRED);
    stale_before = rd(d, STALE);
    d->observed = false;
    d->pending = true;
    dma_wmb();
    start = ktime_get_ns();
    wr(d, DOORBELL, begin ? 1 : 2);
    for (;;) {
        quiet(d, &q);
        if (q.quiescent)
            break;
        if (ktime_get_ns() - start >= GDE_TIMEOUT_NS) {
            d->poison = true;
            return -ETIMEDOUT;
        }
        usleep_range(50, 150);
    }
    dma_rmb();
    r->status = q.status;
    r->has_token = !!(q.status & HAS_TOKEN);
    r->issued_delta = rd(d, ISSUED) - d->issued_before;
    r->retired_delta = rd(d, RETIRED) - d->retired_before;
    r->stale_delta = rd(d, STALE) - stale_before;
    r->cycles = rd(d, CYCLES);
    r->last_pc = rd(d, PC);
    if (q.status != (DONE | (begin ? BEGIN_RESPONSE : gather ? HAS_TOKEN : 0)) ||
        !r->cycles || r->last_pc != (begin ? 0 : expected) || r->issued_delta != expected || r->retired_delta != expected ||
        r->stale_delta) {
        d->poison = true;
        return -EIO;
    }
    if (r->has_token) {
        token = rd(d, RESULT_ID);
        if (token >= GD4_VOCAB) {
            d->poison = true;
            return -EIO;
        }
        r->token_id = token;
        d->last_token = token;
        d->eog = token == 1 || token == 106;
        d->feedback = true;
    }
    if (begin) {
        d->active = true;
        d->next_pos = 0;
        d->feedback = false;
        d->eog = false;
    } else {
        d->next_pos++;
    }
    return 0;
}
