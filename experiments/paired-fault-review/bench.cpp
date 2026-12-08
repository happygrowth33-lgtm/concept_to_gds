#include "Vprobe.h"
#include "verilated.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <iostream>
#include <fstream>
#include <stdexcept>
#include <string>

static std::ofstream events;
struct Burst {unsigned addr,left,bytes;};
using Desc=std::array<uint32_t,6>; // act0, act1, weight, down, dst0, dst1
struct Case {
    std::string name; int op=16;
    Desc d{0x100ff0,0x200ff0,0x300ff0,0x900000,0x1000ff0,0x1100ff0};
    int fault_writer=-1;
    bool rerr=false,clamp=false,reject=false,hold_ar=false;
    unsigned rows=256,width=640;
};
void check(bool condition,const std::string &message) { if(!condition)throw std::runtime_error(message); }
struct Run {
    Vprobe t;
    Case c;
    std::array<std::deque<Burst>,4> q;
    int cycle=0, ar=0,r=0,aw=0,w=0,b=0,good=0,inj=-1,fence=-1,ret=-1;
    int other_beats=-1,other_bursts=-1,original_last=-1,held_peer=-1,delay_beats=0;
    int post_ar=0,after_r=0,natural_stall=0,forced_stall=0,bcwait=0,awstall=0,wstall=0,ret_stall=0,pages=0;
    int wpos=-1,wl=0,last_beat_cycle=-1,last_accept[2]={-1,-1},failed_b[2]={0,0},posaw[2]={0,0};
    unsigned posbytes[2]={}, actbeats[2]={}, wgtbeats[4]={};
    unsigned finmask=0,retfault=0,mask_at_b=0;
    int effective_clamp_clocks=0,pre_block=0,post_block=0,post_offer=0;
    bool accepted=false,passed=true,hold_started=false;
    unsigned held_ar=0, seen_held_post=0;
    std::array<unsigned,4> stalled_addr{},stalled_len{};
    std::string why="ok";
    void gate(bool cond,const char *msg) {if(!cond){ if(passed)why=msg;passed=false; }}
    Run(Case test):c(test) {
        t.clk=0;t.resetn=0;t.cmd_valid=0;t.clamp=0;t.retire_ready=0;t.arready=0;t.rvalid=0;t.rlast=0;t.rresp=0;
        t.awready=0;t.wready=0;t.bvalid=0;t.bresp=0;
        for(int i=0;i<16;i++)t.rdata[i]=0;
        t.opcode=c.op;t.width=c.width;t.rows=c.op==17?640:c.rows;
        t.act0=c.d[0];t.act1=c.d[1];t.weight=c.d[2];t.down_weight=c.d[3];t.dst0=c.d[4];t.dst1=c.d[5];
    }
    void event(const char* kind,int port,int64_t addr,int64_t data){
        events<<c.name<<'\t'<<cycle<<'\t'<<kind<<'\t'<<port<<'\t'<<addr<<'\t'<<data<<'\n';
    }
    int outstanding() const {int n=0;for(auto &p:q)for(auto &x:p)n+=x.left;return n;}
    void tick() {
        t.clk=0;t.resetn=cycle>=4;t.cmd_valid=t.resetn&&!accepted;t.retire_ready=ret>=0 && cycle-ret>=12;
        t.clamp=c.clamp && t.read_phase==2 && (ar>6 || inj>=0);
        t.arready=cycle%11==4 ? 0x7 : 0xf;t.awready=cycle%7>=3;t.wready=cycle%5>=2;
        if(c.hold_ar && t.read_phase==2 && q[2].size()>=2)hold_started=true;
        if(hold_started && (inj<0 || cycle-inj<90))t.arready&=~4;
        t.rvalid=0;t.rresp=0;t.rlast=0;
        bool inject_now=false;
        for(unsigned p=0;p<4;p++){
            if(q[p].empty())continue;
            auto &x=q[p].front();
            bool weight=t.read_phase==2;
            if(c.rerr && weight && inj<0 && p==0 &&
               (q[p].size()<5 || (c.clamp && forced_stall<36)))continue;
            if(c.rerr && weight && p==3 && x.left==1 && inj<0)continue;
            if(c.rerr && weight && p==3 && inj>=0 && cycle-inj<230 && x.left==1){delay_beats++;continue;}
            // Reads are accepted every time RVALID is driven by the actual reader.
            if(cycle%13==int(p+2))continue;
            t.rvalid|=1u<<p;if(x.left==1)t.rlast|=1u<<p;
            if(c.rerr && weight && p==0 && inj<0) {t.rresp|=2;inject_now=true;}
        }
        t.bvalid=last_beat_cycle>=0 && cycle-last_beat_cycle>=19;
        bool final_b=wpos>=0 && posbytes[wpos]==(c.op==17?640:c.rows)*4;
        t.bresp=t.bvalid && final_b && wpos==c.fault_writer ? 2:0;
        t.eval();
        if(t.cmd_ready && t.cmd_valid){accepted=true;event("cmd",-1,c.op,t.rows);}
        check((t.rvalid & ~t.rready)==0,"R model offered a beat while reader unable to accept it");
        if(t.clamp && !t.effective_lane_ready){
            effective_clamp_clocks++;
            if(t.lane_backpressure){if(inj<0)pre_block++;else post_block++;}
            if(inj>=0 && t.compute_offer)post_offer++;
        }
        if(t.clamp && t.lane_backpressure)forced_stall++;
        if(!t.clamp && t.lane_backpressure)natural_stall++;
        if(t.bready&&!t.bvalid)bcwait++;
        if(t.awvalid&&!t.awready)awstall++;
        if(t.wvalid&&!t.wready)wstall++;
        if(t.individual_retire & ~good)gate(false,"destination marked successful without final successful B");
        if(inject_now && (t.rready&1)){
            inj=cycle;other_beats=0;other_bursts=0;
            for(int p=1;p<4;p++)for(auto &x:q[p]){other_beats+=x.left;other_bursts++;}
            event("SLVERR",0,q[0].front().addr,other_beats);
            for(int p=0;p<4;p++)for(const auto &burst:q[p])event("outstanding_at_SLVERR",p,burst.addr,burst.left);
            original_last=q[3].empty()?-1:int(q[3].front().addr);
        }
        if(t.retire_valid){
            if(ret<0)ret=cycle;
            gate(outstanding()==0 && wpos<0 && !t.arvalid && !t.awvalid && !t.wvalid,"retired before bus quiescence");
            gate(t.retired_epoch[0]==9 && t.retired_epoch[1]==9 && t.retired_position[0]==510 && t.retired_position[1]==511 &&
                 t.retired_index[0]==(c.op==17?30:6) && t.retired_index[0]==t.retired_index[1],"retirement tag");
            if(ret==cycle){event("retire",-1,t.individual_retire,t.fault);finmask=t.individual_retire;retfault=t.fault;}
            gate(finmask==t.individual_retire && retfault==t.fault,"retire status unstable while stalled");
            if(!t.retire_ready)ret_stall++;
        } else if(ret>=0 && cycle-ret<12)gate(false,"retire_valid dropped while stalled");
        for(unsigned p=0;p<4;p++){
            if((t.rvalid&t.rready)&(1u<<p)){
                auto &x=q[p].front(); if(t.read_phase==2)wgtbeats[p]++;
                else actbeats[t.read_phase]++;
                if(inj>=0 && cycle>inj)after_r++;
                if(--x.left==0){
                    if(p==3 && int(x.addr)==original_last && held_peer<0){held_peer=cycle;event("delayed_peer_RLAST",p,x.addr,x.left);}
                    q[p].pop_front();
                }
                r++;
            }
            unsigned bit=1u<<p;
            unsigned current_len=(t.arlen>>(8*p))&255;
            if(held_ar&bit)check((t.arvalid&bit) && t.araddr[p]==stalled_addr[p] && current_len==stalled_len[p],"unstable stalled AR");
            if((t.arvalid&~t.arready)&bit){
                stalled_addr[p]=t.araddr[p];stalled_len[p]=current_len;held_ar|=bit;
            }else if((t.arvalid&t.arready)&bit){
                if(c.hold_ar && p==2 && (held_ar&bit) && inj>=0 && cycle-inj>=90){
                    event("AR_held_through_cancel",p,t.araddr[p],current_len+1);seen_held_post++;
                }
                held_ar&=~bit;
            }
            if((t.arvalid&t.arready)&(1u<<p)){
                unsigned addr=t.araddr[p],n=((t.arlen>>(8*p))&255)+1;
                if(c.reject){event("illegal_AR",p,addr,n);ar++; continue;} // First illegal AR is itself the counterexample.
                check(n<=16 && (addr&15)==0 && (addr&4095)+16*n<=4096,"illegal accepted AXI read burst");
                if((addr&4095)==0xff0 && n==1)pages++;
                if(inj>=0 && cycle>inj){post_ar++;event("post_fault_AR",p,addr,n);}
                q[p].push_back({addr,n,n*16});ar++;
            }
        }
        if(t.awvalid&&t.awready){
            check(wpos<0,"second write AW before first B");
            int p=t.awaddr>=c.d[5] && t.awaddr<c.d[5]+uint64_t(c.rows)*4?1:0;
            if(c.op==17)p=t.awaddr>=c.d[5]&&t.awaddr<c.d[5]+2560?1:0;
            check(t.awaddr==c.d[4+p]+posbytes[p] && ((t.awaddr&4095)+(t.awlen+1)*16<=4096),"write address or page");
            wpos=p;wl=t.awlen+1;posaw[p]++;aw++;
        }
        if(t.wvalid&&t.wready){
            check(wpos>=0 && wl>0,"test responder expected accepted AW before W");
            check(t.wstrb==0xffff && t.wlast==(wl==1),"WLAST/strobe");
            for(int i=0;i<4;i++)gate(t.wdata[i]==0,"zero-vector result corruption");
            wl--;posbytes[wpos]+=16;w++;
            if(t.wlast)last_beat_cycle=cycle;
        }
        if(t.bvalid&&t.bready){
            event(final_b?"final_B":"B",wpos,posbytes[wpos],t.bresp);
            check(wpos>=0 && last_beat_cycle>=0,"unmatched B");
            if(final_b){
                last_accept[wpos]=cycle; if(t.bresp)failed_b[wpos]++;else good|=1<<wpos;
                mask_at_b=t.individual_retire;
            }
            wpos=-1;last_beat_cycle=-1;b++;
        }
        t.clk=1;t.eval();cycle++;
    }
    bool run(){
        const int limit=c.rerr ? 55000 : c.reject ? 100 : c.op==17?1100000:125000;
        while(cycle<limit){
            tick();
            if(c.reject && ar)break;
            if(ret>=0 && cycle>ret+12)break;
        }
        gate(accepted,"command not accepted");
        if(c.reject){gate(ar==0&&aw==0&&w==0&&r==0&&b==0,"illegal descriptor issued DMA");}
        gate(ret>=0,"no bounded retirement");
        if(ret>=0){
            const unsigned want_success=c.reject||c.rerr||c.fault_writer==0?0:c.fault_writer==1?1:3;
            const unsigned want_fault=c.reject||c.rerr||c.fault_writer==0?3:c.fault_writer==1?2:0;
            gate(finmask==want_success && retfault==want_fault,"incorrect retired success/fault mask");
            gate(ret_stall==12,"no held final retirement");
        }
        if(c.rerr){
            gate(inj>=0 && other_beats>=24 && other_bursts>=4 && delay_beats>0 && after_r>=24 && held_peer>=inj+230,"missing outstanding/delayed peer RLAST witness");
            gate(!c.hold_ar || seen_held_post>0,"preexisting blocked AR lost");
            gate(post_ar<=4,"new read bursts issued after fault beyond held ARs");
            gate(!c.clamp || (pre_block>=36 && effective_clamp_clocks>=230 && forced_stall>=10 && post_offer==0),"no blocked lane witness");
            gate(aw==0&&w==0&&b==0,"write on read fault");
        }else if(!c.reject){
            unsigned target=(c.op==17?640:c.rows)*4;
            gate(last_accept[0]>=0 && (c.fault_writer==0 ? posaw[1]==0 : last_accept[1]>last_accept[0]),"final B order");
            gate(c.fault_writer<0 || failed_b[c.fault_writer]==1,"missing injected B error");
            gate(posbytes[0]==target && posbytes[1]==(c.fault_writer==0?0:target),"written extent");
            gate(aw==b && bcwait>=19 && wstall>0,"write/backpressure coverage");
            unsigned weight=c.op==17?4177920:(c.width/32)*34*c.rows;
            gate(actbeats[0]*16==(c.width==1024?1088:688) && actbeats[1]==actbeats[0],"activation DMA length");
            for(auto n:wgtbeats)gate(n*16==weight/4,"weight DMA length");
            if(c.fault_writer<0)gate((t.logical_read&0xffffffffu)==weight+16*actbeats[0] && (t.logical_read>>32)==weight+16*actbeats[1] &&
                (t.logical_write&0xffffffffu)==target && (t.logical_write>>32)==target,"legal retirement byte ledger");
        }
        std::cout<<c.name<<","<<passed<<","<<why<<","<<cycle<<","<<ar<<","<<r<<","<<aw<<","<<w<<","<<b<<","
          <<inj<<","<<other_beats<<","<<other_bursts<<","<<delay_beats<<","<<held_peer<<","<<after_r<<","<<post_ar<<","
          <<natural_stall<<","<<forced_stall<<","<<last_accept[0]<<","<<last_accept[1]<<","<<posaw[1]<<","<<bcwait<<","
          <<ret<<","<<finmask<<","<<retfault<<","<<good<<","<<awstall<<","<<wstall<<","<<pages<<","<<ret_stall<<","<<effective_clamp_clocks<<","<<pre_block<<","<<post_block<<","<<post_offer<<"\n";
        return passed;
    }
};
int main(int argc,char**argv){
    events.open("events.tsv");check(bool(events),"event file");events<<"case\tcycle\tevent\tport_or_position\taddress_or_mask_or_bytes\tlength_or_status\n";
    Verilated::commandArgs(argc,argv);std::cout<<std::unitbuf;
    std::cout<<"case,pass,first_failure,cycles,ar,r,aw,w,b,rerr_cycle,other_outstanding_beats,other_outstanding_bursts,delayed_rlast_stall_cycles,delayed_peer_rlast,post_fault_r,post_fault_ar,natural_lane_stalls,clamped_lane_stalls,b0_final,b1_final,pos1_aw,bwait,retire,success_mask,fault_mask,actual_success,aw_stalls,w_stalls,page_splits,retire_stalls,effective_ready_zero_clocks,pre_err_buffered_blocked,post_err_buffered_blocked,post_err_compute_offers_while_clamped\n";
    int failures=0;auto run=[&](Case c){try{failures+=!Run(c).run();}catch(const std::exception&e){std::cerr<<c.name<<": test model exception: "<<e.what()<<"\n";throw;}};
    Case t;t.name="legal16";run(t);t.name="legal17";t.op=17;run(t);t=Case{};
    t.name="legal_Q1024";t.rows=1024;run(t);t=Case{};
    t.name="legal_O1024_to640";t.width=1024;t.rows=640;run(t);t=Case{};
    t.name="B0_final_SLVERR";t.fault_writer=0;run(t);t.name="B1_final_SLVERR";t.fault_writer=1;run(t);t=Case{};
    t.rerr=true;t.name="multi_R_natural";run(t);t.clamp=true;t.name="multi_R_indefinite_lane_backpressure";run(t);t.clamp=false;t.hold_ar=true;t.name="multi_R_pending_AR";run(t);
    auto invalid=[&](std::string name,int arg,uint32_t value,int op=16){Case x;x.name=name;x.op=op;x.d[arg]=value;x.reject=true;run(x);};
    for(int i=0;i<6;i++)invalid("unaligned_arg"+std::to_string(i),i,Case{}.d[i]+1,i==3?17:16);
    invalid("dsts_partial",5,Case{}.d[4]+1008);invalid("dsts_equal",5,Case{}.d[4]);
    invalid("act1_dst0_partial",1,Case{}.d[4]-672);invalid("dst1_matrix_partial",5,Case{}.d[2]+174080-16);
    invalid("act0_matrix_partial",0,Case{}.d[2]-672);invalid("dst0_ddr_cross",4,0x7ffffc10);
    invalid("dst1_32bit_wrap",5,0xffffff00);invalid("weight_ddr_cross",2,0x7fff0000);
    invalid("gate_plus_up_cross",2,0x7fd80000,17);invalid("down_ddr_cross",3,0x7ff00000,17);
    invalid("down_partially_overlaps_up",3,Case{}.d[2]+2*1392640-16,17);
    invalid("dst1_partially_overlaps_down",5,Case{}.d[3]+1392640-16,17);
    invalid("act1_down_partial",1,Case{}.d[3]-672,17);
    Case shape;shape.name="bad_shape";shape.rows=257;shape.reject=true;run(shape);
    Case edge;edge.name="legal_ddr_end";edge.d[5]=0x80000000-1024;run(edge);
    edge=Case{};edge.name="legal_adjacent_destinations";edge.d[5]=edge.d[4]+1024;run(edge);
    edge=Case{};edge.name="legal_shared_readonly_activation";edge.d[1]=edge.d[0];run(edge);
    return failures?1:0;
}
