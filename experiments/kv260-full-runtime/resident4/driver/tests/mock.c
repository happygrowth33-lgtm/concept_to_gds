// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/sha.h>
#endif
/* Both UAPI headers are visible here only to prove the two interfaces cannot be confused. */
#include "../../../resident/driver/gde1.h"
#include "../gde1_ffn4.h"
typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
#include "../geometry.h"
#ifdef GD4_TEST_RELEASE
/* Synthetic authority for the positive path. It exists only in this test binary. */
#define TEST_IMAGE "00000000000000000000000000000000000000000000000000000000000000aa"
struct gd4_release { u32 profile; const char *bitstream_sha256; };
static const struct gd4_release released[] = { { NATIVE_2048, TEST_IMAGE }, { 0, NULL } };
#define GD4_RELEASES 1
#endif
#include "../approval.inc"
#define LEGACY_ROM "c71d25822c35f940976d87d25ef349f394ca938bb8b294bbbe7fcd4b412dbdf9"
#define LEGACY_FUSED_BYTES 75202560U
#define BIT(x) (1U<<(x))
#define dma_wmb() ((void)0)
#define dma_rmb() ((void)0)
#define GDE_TIMEOUT_NS 1000
#define u64_to_user_ptr(x) ((void *)(uintptr_t)(x))
struct gde_mem { void *cpu; u32 dma, filled; };
struct gde_dev {
    struct gde_mem mem[7];
    u8 geometry[32], rom[32];
    bool approved,sealed,poison,active,pending,observed,feedback,eog;
    u32 last_epoch,loaded,next_pos,last_token,issued_before,retired_before;
};
static u32 mmio[32], doors, allocs, selected_id=123, inject, reserved_span;
static u64 time_ns;
static unsigned polls;
static bool copy_fault;
static u64 ktime_get_ns(void){return ++time_ns;}
static void usleep_range(unsigned lo,unsigned hi){time_ns+=lo+hi;}
static u32 rd(struct gde_dev *d,u32 reg);
static void wr(struct gde_dev *d,u32 reg,u32 val);
#include "../command.inc"
static int ensure_memory(struct gde_dev *d)
{
    if(d->mem[0].cpu)return 0;
    u32 base=0x1800000;
    for(unsigned n=0;n<7;n++){
        unsigned i=reserve_order[n];
        assert(n==0 || arena_size[i]<=arena_size[reserve_order[n-1]]);
        d->mem[i].cpu=calloc(1,arena_size[i]);assert(d->mem[i].cpu);
        d->mem[i].dma=base;
        base+=(arena_size[i]+4095)&~4095U;
    }
    reserved_span=base-0x1800000;
    allocs++;
    return 0;
}
static int verify_digest(const void *src,u32 n,const char *expected)
{
    uint8_t out[32];char hex[65];
#ifdef __APPLE__
    CC_SHA256(src,n,out);
#else
    SHA256(src,n,out);
#endif
    for(unsigned i=0;i<32;i++)snprintf(hex+2*i,3,"%02x",out[i]);
    return strcmp(hex,expected) ? -EBADMSG : 0;
}
static size_t copy_from_user(void *dst,void *src,size_t n)
{
    if(copy_fault)return n;
    memcpy(dst,src,n); return 0;
}
#include "../staging.inc"
#define R(reg) mmio[(reg)/4]
enum {GOOD,NO_PROGRESS,BAD_COUNTER,STALE_FAULT,ERROR_CODE,BAD_ID,BAD_PC,BAD_CONFIG};
static u32 launched;
static void complete(void)
{
    u32 count=launched==1?1:R(GATHER)?545:542;
    R(STATUS)=DONE|(launched==1?BEGIN_RESPONSE:R(GATHER)?HAS_TOKEN:0);
    R(FENCE)=DRAINED|PUBLISHED;
    R(ISSUED)+=count;
    R(RETIRED)+=count-(inject==BAD_COUNTER);
    R(STALE)+=(inject==STALE_FAULT);
    if(inject==ERROR_CODE)R(STATUS)|=ERROR|(2u<<5);
    R(RESULT_ID)=inject==BAD_ID?262144:selected_id;
    R(CYCLES)=47;
    R(PC)=inject==BAD_PC?777:launched==1?0:count;
}
static u32 rd(struct gde_dev *d,u32 reg)
{
    (void)d;
    if(reg==STATUS && R(STATUS)==BUSY && ++polls==2)complete();
    if(inject==BAD_CONFIG && reg==ARENA_BASE)return R(reg)+16;
    return R(reg);
}
static void wr(struct gde_dev *d,u32 reg,u32 val)
{
    if(reg==DOORBELL){
        assert(d->pending && (val==1||val==2));
        for(unsigned i=0;i<7;i++)assert(R(ARENA_BASE+4*i)==d->mem[i].dma);
        doors++;polls=0;launched=val;
        if(inject!=NO_PROGRESS){R(STATUS)=BUSY;R(FENCE)=0;}
    }else R(reg)=val;
}
static void reset_regs(void)
{
    memset(mmio,0,sizeof(mmio));
    R(ID)=GD4_HW_ID;R(CONTEXT)=2048;R(PROFILE)=NATIVE_2048;
    R(OPS)=0x00035ffe;R(WARM_COUNT)=542;R(GATHER_COUNT)=545;
    R(SCRATCH_BYTES)=arena_size[3];R(CACHE_BYTES)=arena_size[4];R(ROPE_BYTES)=arena_size[5];
    R(FENCE)=DRAINED;
    inject=GOOD;
}
int main(int argc,char **argv)
{
    assert(argc==5);
    _Static_assert(sizeof(struct gd4_info)==160 && sizeof(struct gd4_load)==24 &&
        sizeof(struct gd4_begin)==40 && sizeof(struct gd4_token)==48 && sizeof(struct gd4_quiet)==16,"frozen UAPI");
    /* No request number, structure size or node is shared with the HP2 fused-FFN ABI. */
    _Static_assert(GD4_ABI!=GDE_ABI && sizeof(struct gd4_info)!=sizeof(struct gde_info),"distinct ABI");
#define DISTINCT(x) ((x)!=GDE_INFO && (x)!=GDE_LOAD && (x)!=GDE_BEGIN && (x)!=GDE_TOKEN && (x)!=GDE_QUIET)
    _Static_assert(DISTINCT(GD4_INFO) && DISTINCT(GD4_LOAD) && DISTINCT(GD4_BEGIN) && DISTINCT(GD4_TOKEN) &&
        DISTINCT(GD4_QUIET),"distinct ioctl numbers");
    assert(strcmp(GD4_DEVICE,GDE_DEVICE) && strcmp(GD4_COMPATIBLE,"nexus,kv260-gemma-decoder-1.0"));
    assert(arena_size[6]==16 && !arena_sha[6] && IMMUTABLE_MASK==0x4e && strcmp(GD4_ROM_SHA256,LEGACY_ROM));
    u64 logical=0;for(unsigned i=0;i<7;i++)logical+=arena_size[i];
    assert(logical==397830672ULL);
    /* Release decision. The production table is empty: nothing is approved, whatever the overlay says. */
    const char *any="1111111111111111111111111111111111111111111111111111111111111111";
#ifndef GD4_TEST_RELEASE
    assert(GD4_RELEASES==0 && sizeof(released)/sizeof(*released)==1 && !released[0].bitstream_sha256);
    assert(!release_match(NATIVE_2048,any,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    assert(!release_match(NATIVE_2048,GD4_ROM_SHA256,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    assert(!release_match(NATIVE_2048,NULL,NULL,NULL));
    assert(!release_match(NATIVE_2048,
        "532eeafe531f32f5e65f7e32706b60c4e182d281e90b8332a5575abb0e712b00",GD4_ROM_SHA256,
        "bb13291aa503f69fe24be08556505ad81cd58f9a994e279ba963606ed8cb65e0"));
    assert(!release_match(NATIVE_2048,
        "532eeafe531f32f5e65f7e32706b60c4e182d281e90b8332a5575abb0e712b00",GD4_ROM_SHA256,
        "1104d75e7e280566fa5beb4e93bcba52399a430ed9ba720daf8ff6149abf7aa8"));
    puts("PASS archived v3 img02 fixture image and geometry refused.");
    puts("PASS archived FFN4 v2 fixture .bit.bin and v2 overlay geometry refused.");
    puts("PASS production release table is empty: no overlay content yields approval.");
#else
    assert(release_match(NATIVE_2048,TEST_IMAGE,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    assert(!release_match(NATIVE_2048,any,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    assert(!release_match(NATIVE_2048,TEST_IMAGE,NULL,NULL));                 /* HP2-style overlay: image digest only */
    assert(!release_match(NATIVE_2048,TEST_IMAGE,LEGACY_ROM,GD4_GEOMETRY_SHA256));
    assert(!release_match(NATIVE_2048,TEST_IMAGE,GD4_ROM_SHA256,any));
    assert(!release_match(NATIVE_2048,TEST_IMAGE,GD4_ROM_SHA256,
        "bb13291aa503f69fe24be08556505ad81cd58f9a994e279ba963606ed8cb65e0"));  /* FFN4 v2 overlay */
    assert(!release_match(NATIVE_2048,TEST_IMAGE,GD4_ROM_SHA256,NULL));
    assert(!release_match(NATIVE_2048,NULL,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    assert(!release_match(0x01080000,TEST_IMAGE,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    assert(!release_match(0x01080003,TEST_IMAGE,GD4_ROM_SHA256,GD4_GEOMETRY_SHA256));
    puts("PASS synthetic release: approval needs image, ROM and geometry digests together; an image-only overlay, the HP2 ROM digest, another geometry or profile is refused.");
#endif
    struct gde_dev d={0};
    memset(d.geometry,0x5a,32);memset(d.rom,0xa5,32);
    struct gd4_info info;
    struct gd4_result r;
    struct gd4_quiet q;
    uint8_t *chunk=malloc(GD4_LOAD_MAX);assert(chunk);
    struct gd4_load l={.arena=1,.bytes=16,.src=(uintptr_t)chunk};
    reset_regs();
    get_info(&d,&info);assert(!info.executable && info.op_mask==0x00035ffe && info.required_ops==NATIVE_OPS);
    quiet(&d,&q);assert(q.quiescent);
    assert(load_chunk(&d,&l)==-EOPNOTSUPP);
    assert(command(&d,true,1,0,0,0,&r)==-EOPNOTSUPP);
    assert(!doors && !allocs && !info.approved && info.abi==2 && info.arena_bytes[6]==16);
    assert(info.geometry_sha256[0]==0x5a && info.rom_sha256[31]==0xa5 && info.immutable_mask==0x4e);
    /* Test-only release authority injection exercises the closed kernel path. */
    d.approved=true;R(OPS)=BIT(1)|BIT(2)|BIT(3)|BIT(4)|BIT(8)|BIT(9)|BIT(10)|BIT(12);
    get_info(&d,&info);assert(!info.executable && info.op_mask==0x171e);
    assert(command(&d,false,1,2,0,1,&r)==-EOPNOTSUPP);
    assert(load_chunk(&d,&l)==-EOPNOTSUPP && !doors && !allocs);
    for(unsigned i=0;i<32;i++){
        R(OPS)=0x00035ffe ^ BIT(i);get_info(&d,&info);assert(!info.executable);
    }
    reset_regs();
    unsigned changed[]={ID,STUBS,CONTEXT,SCRATCH_BYTES,CACHE_BYTES,ROPE_BYTES,PROFILE,WARM_COUNT,GATHER_COUNT};
    for(unsigned i=0;i<sizeof(changed)/sizeof(*changed);i++){
        R(changed[i])^=1;get_info(&d,&info);assert(!info.executable);reset_regs();
    }
    R(PROFILE)=0x01080003;R(WARM_COUNT)=560;R(GATHER_COUNT)=563;
    get_info(&d,&info);assert(!info.executable);reset_regs();
    R(PROFILE)=0x01080000;R(OPS)=0xfffe;R(WARM_COUNT)=632;R(GATHER_COUNT)=636;
    get_info(&d,&info);
    assert(!info.executable && !info.required_ops && info.warmup_retire==632 && info.gather_retire==636);
    assert(command(&d,true,1,0,0,0,&r)==-EOPNOTSUPP && load_chunk(&d,&l)==-EOPNOTSUPP);
    assert(!doors && !allocs);reset_regs();
    l.arena=4;assert(load_chunk(&d,&l)==-EINVAL);
    l.arena=5;assert(load_chunk(&d,&l)==-EINVAL);
    /* The HP2 loader's fifth upload (75,202,560 fused bytes into arena seven) has nowhere to go. */
    l.arena=7;assert(load_chunk(&d,&l)==-EINVAL);
    l.bytes=GD4_LOAD_MAX;assert(load_chunk(&d,&l)==-EINVAL);l.bytes=16;
    assert(!allocs && !d.loaded && LEGACY_FUSED_BYTES>arena_size[6]);
    l.arena=1;l.offset=1;assert(load_chunk(&d,&l)==-EINVAL);
    l.offset=0;l.bytes=GD4_LOAD_MAX+1;assert(load_chunk(&d,&l)==-EINVAL);
    l.arena=2;l.bytes=arena_size[1];memset(chunk,0,l.bytes);
    assert(load_chunk(&d,&l)==-EBADMSG && !d.mem[1].filled && !d.loaded);
    copy_fault=true;assert(load_chunk(&d,&l)==-EFAULT && !d.mem[1].filled);copy_fault=false;
    assert(command(&d,true,1,0,0,0,&r)==-EINVAL);
    unsigned arg=1,chunks=0;u64 total=0;
    for(unsigned i=0;i<7;i++){
        if(!arena_sha[i])continue;
        FILE *f=fopen(argv[arg++],"rb");assert(f);
        for(unsigned off=0;off<arena_size[i];){
            l.arena=i+1;l.offset=off;l.bytes=arena_size[i]-off;
            if(l.bytes>GD4_LOAD_MAX)l.bytes=GD4_LOAD_MAX;
            assert(fread(chunk,1,l.bytes,f)==l.bytes);
            assert(load_chunk(&d,&l)==0);off+=l.bytes;total+=l.bytes;chunks++;
        }
        assert(fgetc(f)==EOF);fclose(f);
    }
    assert(d.loaded==0x4e && allocs==1 && arg==5 && total==289212928ULL);
    assert(reserved_span==397836288U);
    for(unsigned i=0;i<16;i++)assert(((uint8_t *)d.mem[6].cpu)[i]==0);
    l.arena=7;l.offset=0;l.bytes=16;assert(load_chunk(&d,&l)==-EINVAL);
    assert(command(&d,true,0,0,0,0,&r)==-EINVAL);
    assert(command(&d,true,65536,0,0,0,&r)==-EINVAL);
    inject=BAD_CONFIG;assert(command(&d,true,1,0,0,0,&r)==-EIO && !doors);inject=GOOD;
    assert(!command(&d,true,2,0,0,0,&r) && r.retired_delta==1 && !r.has_token);
    assert(load_chunk(&d,&l)==-EPERM && command(&d,true,2,0,0,0,&r)==-ESTALE);
    assert(command(&d,false,1,2,0,0,&r)==-EINVAL);
    assert(command(&d,false,2,262144,0,0,&r)==-EINVAL);
    assert(command(&d,false,2,2,1,0,&r)==-EINVAL);
    assert(!command(&d,false,2,2,0,0,&r) && r.retired_delta==542 && !r.has_token);
    assert(!command(&d,false,2,13,1,1,&r) && r.token_id==123 && r.retired_delta==545);
    assert(command(&d,false,2,5,2,1,&r)==-EINVAL);
    assert(command(&d,false,2,123,2,0,&r)==-EINVAL);
    selected_id=106;
    assert(!command(&d,false,2,123,2,1,&r));
    assert(command(&d,false,2,106,3,1,&r)==-EINVAL);
    selected_id=123;
    for(unsigned bad=BAD_COUNTER;bad<=BAD_PC;bad++){
        struct gde_dev c=d;
        reset_regs();assert(!command(&c,true,3,0,0,0,&r));
        inject=bad;
        assert(command(&c,false,3,2,0,1,&r)==-EIO && c.poison);
        assert(command(&c,false,3,2,0,1,&r)==-EIO);
    }
    reset_regs();
    assert(!command(&d,true,4,0,0,0,&r));
    inject=NO_PROGRESS;
    assert(command(&d,false,4,2,0,1,&r)==-ETIMEDOUT && d.pending && d.poison);
    quiet(&d,&q);assert(!q.quiescent && q.pending);
    R(ISSUED)++;R(STATUS)=DONE;R(FENCE)=PUBLISHED;
    quiet(&d,&q);assert(!q.quiescent && q.pending);
    R(FENCE)=DRAINED;
    quiet(&d,&q);assert(!q.quiescent && q.pending);
    R(FENCE)=DRAINED|PUBLISHED;
    quiet(&d,&q);assert(q.quiescent && !q.pending && d.poison);
    for(unsigned i=0;i<7;i++)free(d.mem[i].cpu);
    free(chunk);
    printf("PASS 4 pinned read-only arenas, %llu bytes, %u successful LOAD chunks, %u page-rounded bytes reserved largest-first; arena seven is 16 zero bytes and unloadable; CSR double only.\n",
           (unsigned long long)total,chunks,reserved_span);
    puts("PASS partial 0x171e and unreleased full masks exposed via INFO; zero allocations, zero doorbells on refusal.");
    puts("PASS 32 single-bit mask changes, offline Q40 refusal, partial native refusal, fallback, context/layout/profile, retired/work counters, feedback/EOG, epoch, copy fault, digest rejection, stale publication and quarantine.");
}
