// Bounded endpoint replay: native A53 op16/op17 blobs and an independent
// eight-row Q8 dot/argmax fixture for op14. AXI accounting samples fast edges.
#include "Vhead_cut_test.h"
#include "absolute_service.hpp"
#include <algorithm>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <array>
#include <cstdint>
#include <cstring>
#include <deque>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using Bytes=std::vector<uint8_t>;
using Beat=std::array<uint8_t,16>;
constexpr uint32_t PROJ=0x01000000,ACT=0x20003000,DST=0x2000f000,SMALL=0x22000000,HEAD=0x30000000;
static void need(bool ok,const std::string& what){if(!ok)throw std::runtime_error(what);}
static Bytes load(const std::string& p){
    std::ifstream f(p,std::ios::binary|std::ios::ate); need(bool(f),p);
    Bytes v(f.tellg());f.seekg(0);f.read(reinterpret_cast<char*>(v.data()),v.size());need(bool(f),p);return v;
}
// Borrow clean file-backed pages from the local fixture. Four shard streams
// can progress independently without a private full-vocabulary weight copy.
class FileView {
    const uint8_t* ptr=nullptr;size_t length=0;
public:
    FileView()=default;
    explicit FileView(const std::string& path){open(path);}
    FileView(const FileView&)=delete;
    FileView& operator=(const FileView&)=delete;
    ~FileView(){if(ptr)munmap(const_cast<uint8_t*>(ptr),length);}
    void open(const std::string& path){
        if(path.empty())return;
        need(!ptr,"mapping already open");
        int fd=::open(path.c_str(),O_RDONLY);need(fd>=0,"fixture open");
        struct stat st{};
        if(fstat(fd,&st)!=0 || st.st_size<=0){close(fd);throw std::runtime_error("fixture length");}
        length=static_cast<size_t>(st.st_size);
        void* m=mmap(nullptr,length,PROT_READ,MAP_PRIVATE,fd,0);close(fd);
        need(m!=MAP_FAILED,"fixture mmap");ptr=static_cast<const uint8_t*>(m);
    }
    size_t size()const{return length;}
    const uint8_t* data()const{return ptr;}
};
struct Job{std::string name;unsigned op,width,rows;uint32_t src1,src2;Bytes act,result;};
struct Burst{uint32_t addr;unsigned remain;uint64_t accepted=0;bool first=true;};
struct WBeat{Beat data;unsigned strb;bool last;uint64_t accepted=0;};
struct Sys{bool issue,retire,ar,aw,w,r,b;Beat data;unsigned resp,bresp;bool last;};
struct PortStats{
    uint64_t ar=0,aw=0,r=0,w=0,b=0,ar_block=0,aw_block=0,r_block=0,w_block=0,b_block=0;
    uint64_t r_budget=0,w_budget=0,r_delay=0,b_delay=0,wait_first=0,wait_b=0;
    uint64_t min_first=UINT64_MAX,max_first=0,min_b=UINT64_MAX,max_b=0,max_reads=0;
    void latency(uint64_t dt,bool read){
        if(read){wait_first+=dt;min_first=std::min(min_first,dt);max_first=std::max(max_first,dt);}
        else{wait_b+=dt;min_b=std::min(min_b,dt);max_b=std::max(max_b,dt);}
    }
};
class Replay{
public:
    Vhead_cut_test d;
    unsigned sh=4000,hh,phase;
    uint64_t next_s,next_h,time=0,head_count=0,sys_count=0;
    const FileView arena;
    AbsoluteService service;
    FileView weights;unsigned expected_token=7;
    std::array<PortStats,4> stats;
    std::array<uint64_t,4> b_aw{},b_w{};
    uint32_t active_addr=ACT,out_addr=DST;
    uint64_t issue_ps=0,issue_h=0,issue_s=0;
    const Job* job=nullptr;
    bool err_r=false,err_b=false;
    std::array<std::deque<Burst>,4> reads,aws;
    std::array<std::deque<WBeat>,4> ws;
    std::array<bool,4> rheld{},bp{};
    std::map<uint32_t,Beat> scratch;
    std::array<std::vector<std::pair<uint32_t,unsigned>>,4> arlog,awlog;
    unsigned rb=0,wb=0,bc=0,resets=0;Bytes actual;
    Sys sample{};
    Replay(const std::string& ap,unsigned period,unsigned phase_ps):hh(period/2),phase(phase_ps),next_s(sh),next_h(hh+phase),arena(ap){
        d.clk=d.head_clk=d.resetn=d.head_resetn=0;d.eval();
    }
    Beat fetch(uint32_t a,unsigned p){
        Beat v{};
        if(a>=SMALL && a<SMALL+65536){need(scratch.count(a),"uninitialized slow read");return scratch.at(a);}
        need(job!=nullptr,"DMA without job");
        if(a>=active_addr && uint64_t(a)+16<=active_addr+job->act.size()){need(p==0,"activation HP owner");memcpy(v.data(),job->act.data()+a-active_addr,16);return v;}
        if(job->op==14){
            if(service.enabled){
                need(a>=HEAD && uint64_t(a)+16<=HEAD+size_t(job->rows)*680,"real head outside mapped rows");
                memcpy(v.data(),weights.data()+a-HEAD,16);return v;
            }
            need(a>=HEAD && a+16<=HEAD+5440,"head weight address");
            for(unsigned i=0;i<16;i++){unsigned off=a-HEAD+i, k=off%34;v[i]=k==0?0:k==1?0x3c:1+off/680;}
            return v;
        }
        need(a>=PROJ && uint64_t(a)+16<=PROJ+arena.size(),"unmapped matrix address");
        memcpy(v.data(),arena.data()+a-PROJ,16);return v;
    }
    void drive(){
        d.m_axi_arready=d.m_axi_awready=d.m_axi_wready=d.m_axi_rvalid=d.m_axi_bvalid=0;
        d.m_axi_rresp=d.m_axi_bresp=d.m_axi_rlast=0;
        if(!d.head_resetn)return;
        for(unsigned i=0;i<4;i++){
            unsigned bit=1u<<i;
            if(reads[i].size()<12 && (head_count+2*i)%9!=2)d.m_axi_arready|=bit;
            if((head_count+3*i)%13<4)d.m_axi_awready|=bit;
            if((head_count+i)%7!=1)d.m_axi_wready|=bit;
            if(bp[i]){d.m_axi_bvalid|=bit;if(err_b)d.m_axi_bresp|=2<<(2*i);}
            if(!reads[i].empty() && (rheld[i] || (head_count+i)%11!=2)){
                const auto& req=reads[i].front();const Beat data=fetch(req.addr,i);
                memcpy(&d.m_axi_rdata[4*i],data.data(),16);d.m_axi_rvalid|=bit;
                if(req.remain==1)d.m_axi_rlast|=bit;
                if(err_r && (req.addr==ACT+32 || req.addr==SMALL+4096+80))d.m_axi_rresp|=2<<(2*i);
            }
        }
    }
    void absolute_drive(){
        d.m_axi_arready=d.m_axi_awready=d.m_axi_wready=d.m_axi_bvalid=d.m_axi_rvalid=0;
        d.m_axi_rresp=d.m_axi_bresp=d.m_axi_rlast=0;
        if(!d.head_resetn || !d.resetn)return;
        unsigned candidates=0;
        for(unsigned p=0;p<4;p++){
            const unsigned bit=1u<<p;
            if(reads[p].size()<12)d.m_axi_arready|=bit;
            if(aws[p].size()<16 && !bp[p])d.m_axi_awready|=bit;
            if(bp[p]){
                if(service.b_due(b_aw[p],b_w[p],time)){d.m_axi_bvalid|=bit;if(err_b)d.m_axi_bresp|=2<<(2*p);}
                else stats[p].b_delay++;
            }
            if(!reads[p].empty() && !rheld[p]){
                if(service.read_due(reads[p].front().accepted,time))candidates|=bit;
                else stats[p].r_delay++;
            }
            if((d.m_axi_wvalid&bit) && ws[p].size()<16)candidates|=bit<<4;
        }
        unsigned grants=service.grants(time,candidates);
        d.m_axi_wready=grants>>4;
        for(unsigned p=0;p<4;p++){
            const unsigned bit=1u<<p;
            if((candidates&bit) && !(grants&bit))stats[p].r_budget++;
            if((candidates&(bit<<4)) && !(grants&(bit<<4)))stats[p].w_budget++;
            if(!rheld[p] && !(grants&bit))continue;
            const auto &v=reads[p].front();
            Beat data=fetch(v.addr,p);memcpy(&d.m_axi_rdata[4*p],data.data(),16);
            d.m_axi_rvalid|=bit;
            if(v.remain==1)d.m_axi_rlast|=bit;
            if(err_r && v.addr==ACT+32)d.m_axi_rresp|=2<<(2*p);
        }
    }
    void transfer(){
        for(unsigned i=0;i<4;i++){
            const unsigned bit=1u<<i;
            PortStats& t=stats[i];
            if(service.enabled){
                t.ar_block+=bool((d.m_axi_arvalid & ~d.m_axi_arready)&bit);
                t.aw_block+=bool((d.m_axi_awvalid & ~d.m_axi_awready)&bit);
                t.r_block+=bool((d.m_axi_rvalid & ~d.m_axi_rready)&bit);
                t.w_block+=bool((d.m_axi_wvalid & ~d.m_axi_wready)&bit);
                t.b_block+=bool((d.m_axi_bvalid & ~d.m_axi_bready)&bit);
            }
            if((d.m_axi_bvalid & d.m_axi_bready)&bit){++t.b;t.latency(time-std::max(b_aw[i],b_w[i]),false);need(bp[i],"unpaired B");bp[i]=false;++bc;}
            if((d.m_axi_arvalid&d.m_axi_arready)&bit){
                unsigned n=((d.m_axi_arlen>>(8*i))&255)+1;uint32_t a=d.m_axi_araddr[i];
                need((a%16)==0 && (a%4096)+16*n<=4096 && ((d.m_axi_arsize>>(3*i))&7)==4 &&
                     ((d.m_axi_arburst>>(2*i))&3)==1,"AR framing");
                reads[i].push_back({a,n,time});++t.ar;t.max_reads=std::max<uint64_t>(t.max_reads,reads[i].size());arlog[i].emplace_back(a,n);
            }
            rheld[i]=(d.m_axi_rvalid&bit) && !(d.m_axi_rready&bit);
            if((d.m_axi_rready&d.m_axi_rvalid)&bit){
                auto& q=reads[i].front();++t.r;if(q.first){t.latency(time-q.accepted,true);q.first=false;}++rb;q.addr+=16;if(--q.remain==0)reads[i].pop_front();
            }
            if((d.m_axi_awvalid&d.m_axi_awready)&bit){
                uint32_t a=d.m_axi_awaddr[i];unsigned n=((d.m_axi_awlen>>(8*i))&255)+1;
                need((a%16)==0 && (a%4096)+16*n<=4096 && ((d.m_axi_awsize>>(3*i))&7)==4 &&
                     ((d.m_axi_awburst>>(2*i))&3)==1,"AW framing");
                aws[i].push_back({a,n,time});++t.aw;awlog[i].emplace_back(a,n);
            }
            if((d.m_axi_wvalid&d.m_axi_wready)&bit){
                WBeat v{};v.accepted=time;++t.w;memcpy(v.data.data(),&d.m_axi_wdata[4*i],16);
                v.strb=(d.m_axi_wstrb>>(16*i))&65535;v.last=d.m_axi_wlast&bit;ws[i].push_back(v);
#ifdef ABS_SCHEDULED
                scheduled_data[i].push_back(v);
#endif
                wb+=__builtin_popcount(v.strb);
            }
            if(!aws[i].empty() && !ws[i].empty()){
                auto& aw=aws[i].front();const auto w=ws[i].front();ws[i].pop_front();
                need(w.last==(aw.remain==1),"WLAST framing");
                if(aw.addr>=SMALL && aw.addr<SMALL+65536){
                    need(i==(d.use_legacy?2u:0u),"slow write wrong HP lane");
                    for(unsigned k=0;k<16;k++)if(w.strb&(1u<<k))scratch[aw.addr][k]=w.data[k];
                }else{
                    need(job && i==0 && aw.addr>=out_addr && aw.addr<out_addr+actual.size(),"head write address/owner");
                    for(unsigned k=0;k<16;k++)if(w.strb&(1u<<k)){
                        need(aw.addr-out_addr+k<actual.size(),"write red zone");actual[aw.addr-out_addr+k]=w.data[k];
                    }
                }
                aw.addr+=16;
                if(--aw.remain==0){need(!bp[i],"B queue overflow");bp[i]=true;b_aw[i]=aw.accepted;b_w[i]=w.accepted;aws[i].pop_front();}
            }
        }
    }
#ifdef ABS_SCHEDULED
    std::map<unsigned,Job> deck;
    std::ostream* scheduler_witness=nullptr;
    std::array<std::vector<WBeat>,4> scheduled_data;
    unsigned retired=0;
    void observe_scheduler(){
        need(!d.begin_mem_valid,"cache begin unexpectedly accessed memory");
        if(d.observe_issue){
            job=&deck.at(d.observed_op);
            for(auto& port:scheduled_data)port.clear();
            unsigned offset=job->op==16?0:job->op==17?1:2;
            active_addr=ACT+offset*4096;out_addr=DST+offset*0x3000;
            need(d.observed_input==active_addr && d.observed_output==out_addr,"scheduled arena address");
            actual.assign(job->result.size(),0xa5);clear_counts();issue_ps=time;
        }
        if(d.observe_retire){
            const unsigned op=job->op;
            const unsigned expected_read=job->act.size()+(op==17 ? 3*1392640u : op==14 ? job->rows*680u : job->width/32*34*job->rows);
            need(!d.retire_fault && d.retire_index==retired+1 && d.retire_epoch==51 && !d.retire_position,"scheduled retirement metadata");
            need(d.retire_reads==expected_read && expected_read==16*rb &&
                 d.retire_writes==wb && wb==job->result.size() && actual==job->result,"scheduled numerical/physical byte mismatch");
            need(d.retire_token==(op==14?expected_token:0),"scheduled token");
            auto& w=*scheduler_witness;
            w<<op<<","<<d.retire_index<<","<<rb<<","<<wb<<","<<bc<<"\n";
            for(unsigned p=0;p<4;p++){
                const auto& t=stats[p];
                w<<p<<","<<t.ar<<","<<t.r<<","<<t.aw<<","<<t.w<<","<<t.b<<"\n";
                for(const auto& [a,n]:arlog[p])w<<"R "<<a<<" "<<n<<"\n";
                for(const auto& [a,n]:awlog[p])w<<"W "<<a<<" "<<n<<"\n";
                for(const auto& beat:scheduled_data[p]){
                    w<<"D "<<beat.strb<<" "<<beat.last<<"\n";
                    w.write(reinterpret_cast<const char*>(beat.data.data()),beat.data.size());
                }
                need(reads[p].empty() && aws[p].empty() && ws[p].empty() && !bp[p],"scheduled retire before drain");
            }
            w.write(reinterpret_cast<const char*>(actual.data()),actual.size());
            need(bool(w),"scheduled witness");
            ++retired;std::cout<<"SCHED,"<<op<<","<<retired<<","<<time-issue_ps<<","<<rb<<","<<wb<<"\n";
        }
    }
    void run_decoder(){
        d.host_begin=d.host_token=d.host_result_ready=0;reset();
        d.host_begin=1;sys();d.host_begin=0;
        while(!d.host_result)sys();
        need(d.host_is_begin && !d.host_status && d.host_retired==1,"scheduled cache begin");
        d.host_result_ready=1;sys();d.host_result_ready=0;
        d.host_token=1;sys();d.host_token=0;
        while(!d.host_result)sys();
        need(!d.host_status && d.host_has_token && !d.host_is_begin && d.host_id==expected_token &&
             d.host_issued==4 && d.host_retired==4 && !d.host_stale && retired==3,"scheduled final result");
    }
#endif
    unsigned step(){
        time=std::min(next_s,next_h);need(time<500000000000ull,"global watchdog");
        bool s=time==next_s,h=time==next_h,sp=s&&!d.clk,hp=h&&!d.head_clk;
        if(service.enabled){if(hp){d.eval();absolute_drive();}}
        else drive();
        d.eval();
        if(sp){
#ifdef ABS_SCHEDULED
            if(d.resetn)observe_scheduler();
#endif
            sample={bool(d.cmd_valid&&d.cmd_ready),bool(d.retire_valid&&d.retire_ready),
                bool(d.ss_arv&&d.ss_arr),bool(d.ss_awv&&d.ss_awr),bool(d.ss_wv&&d.ss_wr),
                bool(d.ss_rv&&d.ss_rr),bool(d.ss_bv&&d.ss_br),{},d.ss_rresp,d.ss_bresp,bool(d.ss_rlast)};
            memcpy(sample.data.data(),&d.ss_rdata[0],16);++sys_count;
        }
        if(hp){if(d.head_resetn && (!service.enabled || d.resetn))transfer();++head_count;}
        if(sp && sample.issue){issue_ps=time;issue_h=head_count;issue_s=sys_count;}
        if(s){d.clk=!d.clk;next_s+=sh;}if(h){d.head_clk=!d.head_clk;next_h+=hh;}
        d.eval();return unsigned(sp)|2*unsigned(hp);
    }
    void sys(){while(!(step()&1)){}}
    void clear_counts(){for(auto& v:stats)v=PortStats{};rb=wb=bc=0;for(auto& v:arlog)v.clear();for(auto& v:awlog)v.clear();}
    void reset(unsigned unilateral=0){
        // The outer memory fabric participates in every destructive reset.
        // In the candidate either external pin must abort both internal domains.
        service.reset(time);
        d.resetn = unilateral==2;
        d.head_resetn = unilateral==1;d.cmd_valid=d.retire_ready=0;
        d.ss_arv=d.ss_awv=d.ss_wv=d.ss_rr=d.ss_br=0;
        for(unsigned i=0;i<4;i++){reads[i].clear();aws[i].clear();ws[i].clear();rheld[i]=bp[i]=false;}
        for(int i=0;i<6;i++)sys();
        ++resets;
        if(unilateral){
            for(int i=0;i<5;i++){sys();need(!d.retire_valid && !d.cmd_ready,"publication under a unilateral reset");}
            d.resetn=d.head_resetn=1;
        }else if(resets%2){
            d.resetn=1;for(int i=0;i<2;i++)sys();
            while(!(step()&2)){} d.head_resetn=1;
        }else{
            while(!(step()&2)){} d.head_resetn=1;
            for(int i=0;i<2;i++)sys();
            d.resetn=1;
        }
        for(int i=0;i<6;i++){sys();need(!d.retire_valid,"phantom post-reset retirement");}clear_counts();
    }
    void slow(bool legacy){
        d.use_legacy=legacy;d.cmd_op=legacy?6:2;job=nullptr;clear_counts();
        const uint32_t base=SMALL+(legacy?4096:0);err_r=err_b=legacy;
        // Whole burst W data may precede AW. A short initial run exercises FIFO fullness.
        d.ss_wstrb=0xffff;d.ss_wv=1;d.ss_awaddr=base;d.ss_awlen=15;
        unsigned k=0;bool a=false;
        for(unsigned t=0;k<16 || !a;t++){
            need(t<150,"slow W/AW deadlock");d.ss_awv=!a && t>=6;d.ss_wv=k<16;d.ss_wlast=k==15;
            for(unsigned j=0;j<4;j++)d.ss_wdata[j]=base+100*k+j;
            sys();if(sample.w)++k;if(sample.aw)a=true;
        }
        d.ss_wv=d.ss_awv=0;d.ss_br=0;for(int i=0;i<16;i++)sys();
        d.ss_br=1;do{sys();}while(!sample.b);need(sample.bresp==(legacy?2u:0u),"slow B response");d.ss_br=0;
        // Ten four-beat reads on consecutive source clocks. Hold RREADY low
        // until the far-side FIFO fills, then drain across multiple pointer wraps.
        unsigned requests=0,beats=0;
        for(unsigned t=0;beats<40;t++){
            need(t<350,"slow R deadlock");
            d.ss_araddr=base+64*(requests%4);d.ss_arlen=3;d.ss_arv=requests<10;
            d.ss_rr=t>=26 && t%5!=2;sys();
            if(sample.ar)++requests;
            if(!sample.r)continue;
            unsigned k=beats%16;
            need(sample.resp==(legacy && k==5 ? 2u:0u) && sample.last==(beats%4==3),"slow R framing/error");
            std::array<uint32_t,4> want{};for(unsigned j=0;j<4;j++)want[j]=base+100*k+j;
            need(!memcmp(sample.data.data(),want.data(),16),"slow returned payload");++beats;
        }
        d.ss_arv=d.ss_rr=0;need(requests==10 && arlog[legacy?2:0].size()==10 && awlog[legacy?2:0].size()==1 &&
                        rb==40 && wb==256 && bc==1,"slow address count");
        err_r=err_b=false;
        std::cout<<"slow,"<<legacy<<",40,256\n";
    }
    void issue(const Job& j,unsigned seq,bool invalid){
        job=&j;clear_counts();actual.assign(j.result.size(),0xa5);
        d.cmd_op=j.op;d.cmd_width=j.width;d.cmd_rows=j.rows;d.cmd_src0=ACT;
        d.cmd_src1=j.src1;d.cmd_src2=j.src2;d.cmd_dst=invalid?j.src1:DST;
        d.cmd_index=seq;d.cmd_epoch=seq+100;d.cmd_position=seq+3;d.cmd_valid=1;
        do{sys();}while(!sample.issue);d.cmd_valid=0;
        // Shared mux selection remains a head opcode as in the production scheduler;
        // every input in the transferred job, including the specific opcode, changes.
        d.cmd_op=j.op==14?16:14;d.cmd_src0=d.cmd_src1=d.cmd_src2=d.cmd_dst=0xdead0000;
        d.cmd_width=d.cmd_rows=31;d.cmd_index=d.cmd_epoch=d.cmd_position=65535;d.eval();
    }
    void run(const Job& j,unsigned seq,int fault,std::ostream& witness){
        err_r=fault==2;err_b=fault==3;uint64_t t0=time;issue(j,seq,fault==1);
        while(!d.retire_valid){sys();need(time-t0<300000000000ull,"job timeout");}
        const uint64_t end_ps=time,elapsed_h=head_count-issue_h,elapsed_s=sys_count-issue_s;
        const bool bad=fault!=0;
        auto verify=[&](){
            need(d.retire_valid && !d.cmd_ready && bool(d.retire_fault)==bad && d.retire_index==seq &&
                 d.retire_epoch==seq+100 && d.retire_position==seq+3,"metadata/fault or retirement not stable");
            need(d.retire_reads==16*rb && d.retire_writes==wb,"retirement byte accounting");
            need(d.retire_token==((j.op==14&&!bad)?expected_token:0u),"token result");
        };
        for(int t=0;t<7;t++){verify();sys();}
        verify();for(unsigned i=0;i<4;i++)need(reads[i].empty()&&aws[i].empty()&&ws[i].empty()&&!bp[i],"undrained AXI at retire");
        if(!bad){
            need(actual==j.result && wb==j.result.size(),"native numeric output mismatch "+j.name);
            const uint32_t want=j.act.size()+(j.op==17?3u*1392640:j.op==14?j.rows*680u:j.width/32*34*j.rows);
            need(16*rb==want,"good read total");
        }
        if(fault==1)need(rb==0 && wb==0,"invalid descriptor touched DDR");
        if(fault==2)need(rb>0 && !wb,"read error escaped");
        if(fault==3)need(bc==1 && wb==256,"B error escaped");
        if(service.enabled){
            std::cout<<"ABS,"<<j.name<<","<<fault<<","<<(end_ps-issue_ps)<<","<<elapsed_h<<","<<elapsed_s<<"\n";
            for(unsigned p=0;p<4;p++){
                const auto& t=stats[p];
                std::cout<<"PORT,"<<j.name<<","<<p<<","<<t.ar<<","<<t.r<<","<<t.aw<<","<<t.w<<","<<t.b
                    <<","<<t.ar_block<<","<<t.r_block<<","<<t.aw_block<<","<<t.w_block<<","<<t.b_block
                    <<","<<t.r_budget<<","<<t.w_budget<<","<<t.r_delay<<","<<t.b_delay<<","<<t.max_reads
                    <<","<<(t.ar?t.min_first:0)<<","<<t.max_first<<","<<t.wait_first<<","<<(t.b?t.min_b:0)<<","<<t.max_b<<","<<t.wait_b<<"\n";
                if(t.ar)need(t.min_first>=service.first_ps,"early first R handshake");
                if(t.b)need(t.min_b>=service.response_ps,"early B handshake");
            }
            if(j.op==14 && !bad){
                for(unsigned p=0;p<4;p++){
                    size_t k=0;
                    auto region=[&](uint32_t a,unsigned size){
                        while(size){
                            unsigned n=std::min({16u,(4096-(a%4096))/16,size/16});
                            need(k<arlog[p].size() && arlog[p][k++]==std::make_pair(a,n),"LM physical burst geometry");
                            a+=16*n;size-=16*n;
                        }
                    };
                    if(p==0)region(ACT,688);
                    unsigned shard_size=j.rows*680/4;region(HEAD+p*shard_size,shard_size);
                    need(k==arlog[p].size(),"LM unexpected AR tail");
                }
            }
        }
        witness<<j.name<<","<<fault<<","<<seq<<","<<rb<<","<<wb<<","<<bc<<"\n";
        for(unsigned p=0;p<4;p++){
            for(const auto& [a,n]:arlog[p])witness<<"R "<<p<<" "<<a<<" "<<n<<"\n";
            for(const auto& [a,n]:awlog[p])witness<<"W "<<p<<" "<<a<<" "<<n<<"\n";
        }
        witness.write(reinterpret_cast<const char*>(actual.data()),actual.size());
        std::cout<<j.name<<","<<fault<<","<<rb<<","<<wb<<","<<bc<<","<<(time-t0)<<" ps\n";
        d.retire_ready=1;sys();need(sample.retire,"retire handshake");d.retire_ready=0;err_r=err_b=false;
    }
};
int main(int argc,char** argv)try{
    need(argc==6 || argc==11,"usage test ARENA FIXTURE HEAD_PERIOD_PS PHASE_PS WITNESS");
    Replay sim(argc==11 && std::string(argv[10])=="lm" ? "" : argv[1],std::stoul(argv[3]),std::stoul(argv[4]));std::ofstream witness(argv[5],std::ios::binary);
    std::string fixture=argv[2];std::ifstream list(fixture+"/cases.tsv");std::map<unsigned,Job> cases;
    Job j;unsigned layer;while(list>>j.name>>j.op>>layer>>j.width>>j.rows>>j.src1>>j.src2){
        if(j.name!="L10-decode-0" && j.name!="op16-blk.0.attn_q.weight")continue;
        j.src1+=PROJ;if(j.src2)j.src2+=PROJ;j.act=load(fixture+"/"+j.name+"/act.bin");
        j.result=load(fixture+"/"+j.name+(j.op==17?"/down.bin":"/gate.bin"));cases[j.op]=j;
    }
    Job lm{"lm8",14,640,8,HEAD,0,Bytes(688),Bytes{7,0,0,0}};
    for(unsigned i=0;i<680;i++){unsigned k=i%34;lm.act[i]=k==0?0:k==1?0x3c:1;}
    if(argc==11){
        unsigned rows=std::stoul(argv[8]),want=std::stoul(argv[9]);
        std::string mode=argv[10];
        need(mode=="matrix" || mode=="lm" || mode=="body","invalid scope");
        sim.service.configure(std::stoul(argv[6]),std::stoul(argv[3]));
        sim.expected_token=want;
        if(mode!="body"){
            sim.weights.open(argv[7]);need(sim.weights.size()==262144u*680,"frozen head arena length");
            lm.name="lm"+std::to_string(rows);lm.rows=rows;lm.act.assign(688,0);lm.act[1]=0x3c;lm.act[2]=1;
            lm.result.resize(4);memcpy(lm.result.data(),&want,4);
        }
#ifdef ABS_SCHEDULED
        sim.scheduler_witness=&witness;sim.deck=cases;sim.deck[14]=lm;sim.run_decoder();
        std::cout<<"PASS\n";return 0;
#endif
        sim.reset();
        if(mode!="body")sim.run(lm,1,0,witness);
        if(mode!="lm"){sim.run(cases.at(16),6,0,witness);sim.run(cases.at(17),7,0,witness);}
        need(bool(witness),"diagnostic witness");std::cout<<"PASS\n";return 0;
    }
    sim.reset();sim.slow(false);sim.run(lm,1,0,witness);sim.slow(true);
    sim.issue(cases.at(16),2,false);while(!sim.rb)sim.sys();sim.reset();
    if(std::stoul(argv[3])!=8000){
        for(unsigned pin=1;pin<=2;pin++){
            sim.issue(cases.at(16),2,false);while(!sim.rb)sim.sys();sim.reset(pin);
        }
    }
    sim.run(cases.at(16),3,1,witness);sim.run(cases.at(16),4,2,witness);
    sim.run(cases.at(16),5,3,witness);sim.run(cases.at(16),6,0,witness);
    sim.run(cases.at(17),7,0,witness);sim.run(lm,8,0,witness);sim.slow(false);
    need(bool(witness),"witness output");std::cout<<"PASS\n";
    return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 2;}
