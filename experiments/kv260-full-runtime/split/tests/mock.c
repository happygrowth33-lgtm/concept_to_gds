/* Linux userspace MMIO harness. Compile the production command and file
 * handlers unchanged; replace only MMIO, DMA allocation and OS interfaces. */
#define _GNU_SOURCE
#include "../driver/spn1.h"
#include "fixed_model.h"
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <sys/wait.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define __user
#define U64_MAX UINT64_MAX
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define lower_32_bits(x) ((u32)(x))
#define u64_to_user_ptr(x) ((void *)(uintptr_t)(x))
#define access_ok(p,n) ((p)!=NULL)
#define current getpid()
#define task_tgid(p) (p)
#define get_task_pid(p,ty) (p)
#define put_pid(p) ((void)(p))
#define wake_up_all(p) ((void)(p))
#define mutex_lock(p) ((void)(p))
#define mutex_unlock(p) ((void)(p))
#define mutex_lock_interruptible(p) (0)
#define ERESTARTSYS 512
#define container_of(p,t,f) ((t *)((char *)(p)-offsetof(t,f)))
#define dma_wmb() ((void)0)
#define dma_rmb() ((void)0)
#define readl(p) (*(u32 *)(p))
#define readl_poll_timeout(addr,status,cond,delay,timeout) ((status=readl(addr)),(cond)?0:-ETIMEDOUT)
enum { ID=0,START=4,STATUS=8,BASE=12,LENGTH=16,ROWS=20,BATCH=24,CYCLES=28,BYTES=32,
       ROWS_DONE=36,EMITTED=40,FLAGS=44,ACT_BEATS=48,WEIGHT_BEATS=52,OUT_BASE=60,
       OUT_LEN=64,WRITE_BYTES=68,B_RESPONSES=72,WRITE_FAULT=76,BLOCKS=84,WEIGHT_BASE=100,MODE=104,
       BUSY=1,DONE=2,FAULT=4,FMODE_WRITE=2 };
struct inode { int unused; };
struct file {void *private_data; int f_mode;};
struct spn_slot {u64 handle;u32 offset,rows,blocks;};
struct spn_dev {
    int misc,lock,clients; void *owner;
    bool opened,removing,pending;
    void *act,*weights,*out,*regs;
    u32 act_dma,weight_dma,out_dma,used,nslots,ready;
    struct spn_info info;
    struct spn_slot slots[SPN_MAX_TENSORS+1];
    u64 next_handle;
};
#undef current
#define current ((void*)(intptr_t)getpid())
static struct spn_dev dev;
static u32 regs[32];
static struct file file;
static int mode_fault,copyout_fault,partial_read;

static unsigned long copy_from_user(void *dst,const void *src,size_t n)
{
    struct iovec local={dst,n}, remote={(void *)src,n};
    return process_vm_readv(getpid(),&local,1,&remote,1,0)==(ssize_t)n?0:n;
}
static unsigned long copy_to_user(void *dst,const void *src,size_t n)
{
    struct iovec local={(void *)src,n},remote={dst,n};
    if(copyout_fault){copyout_fault=0;return n;}
    return process_vm_writev(getpid(),&local,1,&remote,1,0)==(ssize_t)n?0:n;
}
static void writel(u32 value,void *addr)
{
    *(u32 *)addr=value;
    if(addr!=dev.regs+START)return;
    u32 blocks=regs[BLOCKS/4],rows=regs[ROWS/4],b=regs[BATCH/4];
    u32 stride=34*blocks,as=ALIGN(stride,16),ws=ALIGN(stride*rows,16);
    u32 off=regs[WEIGHT_BASE/4]-dev.weight_dma;
    if(value!=3 || regs[MODE/4]!=1 || regs[BASE/4]!=dev.act_dma || off%16 ||
       off>dev.info.weight_bytes || ws>dev.info.weight_bytes-off || regs[OUT_BASE/4]!=dev.out_dma ||
       regs[LENGTH/4]!=as*b+ws || regs[OUT_LEN/4]!=8*rows*b) abort();
    for(u32 i=stride*rows;i<ws;i++) if(((uint8_t*)dev.weights)[off+i])abort();
    for(u32 t=0;t<b;t++)
        for(u32 i=stride;i<as;i++)if(((uint8_t*)dev.act)[as*t+i])abort();
    regs[STATUS/4]=mode_fault==1?BUSY:mode_fault==2?FAULT:DONE;
    regs[ACT_BEATS/4]=as*b/16;regs[WEIGHT_BEATS/4]=ws/16;
    regs[BYTES/4]=as*b+ws+(mode_fault==3?16:0);
    regs[WRITE_BYTES/4]=8*rows*b;regs[B_RESPONSES/4]=(rows*b+31)/32;
    regs[WRITE_FAULT/4]=mode_fault==4;
    regs[ROWS_DONE/4]=rows;regs[EMITTED/4]=rows*b;regs[CYCLES/4]=1;
    if(mode_fault)return;
    for(u32 r=0;r<rows;r++)for(u32 t=0;t<b;t++)
        if(fc_q40(dev.weights+off+r*stride,dev.act+t*as,blocks,&((int64_t*)dev.out)[r*b+t]))abort();
}
#include "../driver/spn_file.inc"

static int syscall_rc(long v){if(v<0){errno=-v;return -1;}return (int)v;}
int mock_spn_open(void)
{
    if(!dev.regs){
        unsigned mib=getenv("MOCK_SPN_MIB")?atoi(getenv("MOCK_SPN_MIB")):64;
        dev.info=(struct spn_info){.tag=SPN_TAG,.prg_tag=SPN_PRG_TAG,.activation_bytes=1<<20,
            .weight_bytes=mib<<20,.output_bytes=262144,.max_tensors=126,.pl_hz=200000000};
        dev.info.resident_bytes=dev.info.weight_bytes-(dev.info.weight_bytes<SPN_FULL_BYTES?SPN_STREAM_BYTES:0);
        dev.act_dma=0x11000000;dev.out_dma=0x12000000;dev.weight_dma=0x20000000;
        dev.act=malloc(dev.info.activation_bytes);dev.out=malloc(dev.info.output_bytes);
        dev.weights=malloc(dev.info.weight_bytes);dev.regs=regs;
        if(!dev.act || !dev.out || !dev.weights)abort();
        memset(dev.weights,0xa5,dev.info.weight_bytes);memset(dev.act,0xa5,dev.info.activation_bytes);
    }
    struct file f={.private_data=&dev.misc,.f_mode=FMODE_WRITE};
    int rc=syscall_rc(spn_open(NULL,&f));
    if(rc<0)return rc;
    file=f;return 975;
}
int mock_spn_ioctl(int fd,unsigned long cmd,void *arg)
{
    if(fd!=975 || !dev.opened){errno=EBADF;return -1;}
    return syscall_rc(spn_ioctl(&file,cmd,(unsigned long)arg));
}
ssize_t mock_spn_read(int fd,void *buf,size_t len)
{
    if(fd!=975 || !dev.opened){errno=EBADF;return -1;}
    int n=syscall_rc(spn_read(&file,buf,len,NULL));
    return partial_read && n>0 ? n-1:n;
}
void mock_spn_close(int fd){(void)fd;spn_release(NULL,&file);}
void mock_fault(int m){mode_fault=m;}
void mock_short_read(int m){partial_read=m;}
#define CHECK(x) do {if(!(x)){fprintf(stderr,"FAIL %d %s errno=%d\n",__LINE__,#x,errno);abort();}} while(0)

int mock_edge_tests(void)
{
    uint8_t data[34]={0};
    int64_t score=123;
    struct spn_load load={.src=(uintptr_t)data,.blocks=1,.rows=1};
    struct spn_submit j={.activation=(uintptr_t)data,.rows=1,.blocks=1,.batch=1};
    int fd=mock_spn_open();
    CHECK(fd==975);
    CHECK(mock_spn_open()==-1 && errno==EBUSY);
    CHECK(mock_spn_ioctl(fd,SPN_LOAD,&load)==0);
    j.handle=load.handle;
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==0);
    CHECK(mock_spn_read(fd,&score,8)==8 && score==0);
    CHECK(mock_spn_read(fd,&score,8)==-1 && errno==ENODATA);
    j.rows=2;
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==EINVAL);
    j.rows=1; j.activation=1;
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==EFAULT);
    j.activation=(uintptr_t)data;
    copyout_fault=1;
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==EFAULT);
    CHECK(mock_spn_read(fd,&score,8)==-1 && errno==ENODATA);
    for(int f=2;f<=4;f++){
        mode_fault=f;
        CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==EIO);
        CHECK(mock_spn_read(fd,&score,8)==-1 && errno==ENODATA);
    }
    mode_fault=1;
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==ETIMEDOUT);
    CHECK(mock_spn_ioctl(fd,SPN_LOAD,&load)==-1 && errno==EBUSY);
    mock_spn_close(fd);
    CHECK(mock_spn_open()==-1 && errno==EBUSY);
    regs[STATUS/4]=0;
    CHECK(mock_spn_open()==-1 && errno==EBUSY);
    regs[STATUS/4]=FAULT;mode_fault=0;
    CHECK(mock_spn_open()==975);
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==ESTALE);
    dev.used=dev.info.resident_bytes;
    CHECK(mock_spn_ioctl(fd,SPN_LOAD,&load)==0 && !load.resident);
    j.handle=load.handle;
    load.src=1;
    CHECK(mock_spn_ioctl(fd,SPN_LOAD,&load)==-1 && errno==EFAULT);
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==ESTALE);
    load.src=(uintptr_t)data;
    CHECK(mock_spn_ioctl(fd,SPN_LOAD,&load)==0);
    j.handle=load.handle;
    load.resident_only=1;
    CHECK(mock_spn_ioctl(fd,SPN_LOAD,&load)==-1 && errno==ENOSPC);
    CHECK(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==0);
    CHECK(mock_spn_read(fd,(void*)1,8)==-1 && errno==EFAULT);
    CHECK(mock_spn_read(fd,&score,8)==-1 && errno==ENODATA);
    pid_t child=fork();
    CHECK(child>=0);
    if(!child)_exit(mock_spn_ioctl(fd,SPN_SUBMIT,&j)==-1 && errno==EPERM?0:1);
    int status;
    CHECK(waitpid(child,&status,0)==child && WIFEXITED(status) && !WEXITSTATUS(status));
    mock_spn_close(fd);
    return 0;
}
