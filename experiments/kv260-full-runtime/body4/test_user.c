/* Unit exercise of the real user provider/collective receipt checks. */
#include "driver/prj4.h"
#include "../projection_iface.h"
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
int fc_submit_body4(const char *,const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
static unsigned n,reads,mode;
int test_open(const char *s,int flags,...){assert(!strcmp(s,PRJ4_DEVICE));(void)flags;return 44;}
int test_close(int fd){assert(fd==44);return 0;}
int test_ioctl(int fd,unsigned long cmd,...){
    va_list p;va_start(p,cmd);void *arg=va_arg(p,void*);va_end(p);assert(fd==44);
    if(cmd==PRJ4_INFO){struct prj4_info *i=arg;*i=(struct prj4_info){.abi=1,.workers=4,.max_rows=4096,.leaf_cap=PRJ4_LEAF_CAP,.pl_hz=125000000};return 0;}
    assert(cmd==PRJ4_SUBMIT);
    struct prj4_job *j=arg;n=j->rows;
    unsigned pairs=(n+1)/2, left=pairs, first=0;
    for(unsigned k=0;k<4;k++){
        unsigned parts=4-k,nu=(left+parts-1)/parts,count=n-first <2*nu?n-first:2*nu;
        if(!count)break;
        unsigned A=(34*j->blocks+15)/16, W=(34*j->blocks*count+15)/16;
        j->child[k]=(struct prj4_child){.first=first,.count=count,.status=2,.cycles=33+k,
            .bytes=16*(A+W),.rows_done=count,.emitted=count,.act_beats=A,.weight_beats=W,.write_bytes=8*count,.b_responses=(8*count+255)/256};
        j->launched_mask|=1u<<k;first+=count;left-=nu;
    }
    j->valid_mask=j->completed_mask=j->launched_mask;
    if(mode==1)j->valid_mask=0;
    if(mode==2)j->child[0].act_beats*=2;
    if(mode==3){errno=ETIMEDOUT;return -1;}
    return 0;
}
ssize_t test_read(int fd,void *out,size_t size){assert(fd==44&&size==8*n);reads++;for(unsigned k=0;k<n;k++)((int64_t*)out)[k]=k-33ll;return size;}
int main(void){
    uint8_t dummy=0;int64_t out[4096];struct fc_stats st;unsigned cases=0;
    unsigned shapes[]={1,2,3,5,7,8,255,256,640,1023,1024,2048,4095,4096};
    unsigned L[]={20,32,64};
    for(unsigned i=0;i<sizeof(shapes)/sizeof(shapes[0]);i++)for(unsigned k=0;k<3;k++){
        unsigned R=shapes[i];
        int rc=fc_submit_body4("test",&dummy,&dummy,L[k],R,1,out,&st);
        if(rc)fprintf(stderr,"case R=%u L=%u rc=%d errno=%d\n",R,L[k],rc,errno);
        assert(!rc);
        assert(st.out_bytes==8*R && st.b_responses && out[0]==-33 && out[R-1]==R-34ll);
        cases++;
    }
    unsigned before=reads;
    for(mode=1;mode<=3;mode++)assert(fc_submit_body4("test",&dummy,&dummy,20,4096,1,out,&st)<0);
    assert(reads==before);
    puts("{\"software_ioctl_cases\":42,\"faults\":3,\"no_faulted_read\":true}");
}
