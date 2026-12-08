#include "Vop17_pair.h"
#include <array>
#include <vector>
#include <deque>
#include <fstream>
#include <iostream>
#include <cstring>
#include <stdexcept>
#include <string>
using D=Vop17_pair;
using Word=std::array<uint32_t,4>;
using Buffer=std::vector<uint8_t>;
const uint32_t ACT[2]={0x20003000,0x20003400}, DST[2]={0x2000f000,0x20011000};
const uint32_t WEIGHT=0x01000000+3133440,SIZE=1392640,SHARD=SIZE/4;
const uint32_t MATRIX[3]={WEIGHT, WEIGHT+SIZE,0x01000000+1740800};
void ck(bool x,const char* why){if(!x)throw std::runtime_error(why);}
Buffer file(const std::string& path,unsigned size){std::ifstream f(path,std::ios::binary);Buffer b(size);f.read((char*)b.data(),size);ck(f.gcount()==size && f.peek()==EOF,"fixture length");return b;}
#include "stages.hpp"
struct Burst{uint32_t addr,n,due;};
struct Metrics{unsigned ar=0,rb=0,act=0,arstall=0,rstall=0,first_r=0,last_r=0,peak=0,first_weight=0,last_weight=0;};
void tick(D& d){d.clk=1;d.eval();d.clk=0;d.eval();}
int main(int argc,char**argv)try{
    ck(argc==4,"usage: BENCH fixture_dir pair(0|1) stalls(0|1)");
    const std::string src=argv[1];const bool pair=std::stoi(argv[2]);const unsigned mode=std::stoi(argv[3]); bool stalls=mode!=0;
    Buffer weights[3]={file(src+"/w0",SIZE),file(src+"/w1",SIZE),file(src+"/w2",SIZE)};
    Buffer acts[]={file(src+"/act0",688),file(src+"/act1",688)};
    Stages stages[2];for(int h=0;h<2;h++) stages[h].load(src,h);
    Buffer result[]={Buffer(2560),Buffer(2560)};
    const Buffer final_gold[]={file(src+"/final0",2560),file(src+"/final1",2560)};
    D d;d.clk=0;d.resetn=0;d.cmd_valid=0;d.rvalid=0;d.bvalid=0;d.eval();tick(d);tick(d);d.resetn=1;
    d.pair_mode=pair;d.retire_ready=1;d.weight=WEIGHT;d.down_weight=MATRIX[2];d.act1=ACT[1];d.dst1=DST[1];
    std::array<std::deque<Burst>,4> reads;
    std::array<Metrics,4> m{};
    unsigned first_visible[2]{},last_visible[2]{},last_b[2]{},head_done[2]{},ret_wait=0,blocked_hp2=0;
    unsigned req=0,retire=0,aw_total=0,w_total=0,b_total=0,last_aw=0,aw_len=0,wdue=0,slot=0;
    unsigned write_cursor[2]={},act_cursor[2]={},matrix_cursor[4]={},ret_at[2]={},start_at[2]={};
    unsigned min_w=0,last_w=0,aw_stall=0,w_stall=0,replies=0;
    bool have_aw=false,pending_b=false;std::deque<std::pair<Word,bool>> wbuf;
    std::array<bool,4> held_r{};
    uint32_t previous_ar[4]={},previous_len[4]={}; unsigned previous_stalled=0;
    unsigned phase_beats[3][4]{},phase_ars[3][4]{},committed_w[2]{};
    auto matrix_for=[](uint32_t addr){for(unsigned s=0;s<3;s++)if(addr>=MATRIX[s]&&addr<MATRIX[s]+SIZE)return s;
        throw std::runtime_error("weight read outside three FFN matrices");};
    for(unsigned t=1;t<=600000;t++){
        d.cmd_valid=!req || (!pair && req==1 && retire==1);
        d.position=(req==0 || pair)?0:1;d.act0=ACT[d.position];d.dst0=DST[d.position];
        d.rvalid=d.rlast=d.arready=0;
        for(unsigned p=0;p<4;p++){
            bool blocked=mode==2 && p==2 && t%509<103;
            if(blocked)blocked_hp2++;
            if(!blocked && (!stalls || (t+11*p)%9!=2))d.arready|=1<<p;
            if(reads[p].empty() || reads[p].front().due>t || (!held_r[p]&&(blocked || (stalls&&(t+11*p)%13==5))))continue;
            const Burst& r=reads[p].front();const uint8_t* bytes=nullptr;
            for(unsigned h=0;h<2;h++)if(r.addr>=ACT[h] && r.addr<ACT[h]+688)bytes=&acts[h][r.addr-ACT[h]];
            if(!bytes){unsigned s=matrix_for(r.addr);bytes=&weights[s][r.addr-MATRIX[s]];}
            memcpy(&d.rdata[4*p],bytes,16);d.rvalid|=1<<p;if(r.n==1)d.rlast|=1<<p;
        }
        d.awready=!stalls||t%19==3;d.wready=!stalls||t%7!=1;d.bvalid=pending_b && t>=wdue;
        d.retire_ready=!stalls || ret_wait==23;
        d.eval();ck(!d.agreement_error,"paired weight burst divergence");
        for(unsigned h=0;h<(pair?2u:1u);h++){
            unsigned pos=pair?h:retire;
            if(pos<2){
                stages[pos].observe(d,h,t);
                if(((d.individual_retire>>h)&1) && !head_done[pos]){
                    ck(d.retired_position[h]==pos && d.retired_epoch[h]==pos+1 && d.retired_index[h]==30,"retirement identity");head_done[pos]=t;
                    ck(committed_w[pos]==2560 && last_b[pos]!=0,"head retired before output visibility or B");
                }
            }
        }
        for(unsigned p=0;p<4;p++){
            if(previous_stalled&(1<<p)) ck((d.arvalid&(1<<p)) && previous_ar[p]==d.araddr[p] &&
                previous_len[p]==((d.arlen>>(8*p))&255),"AR changed under contention");
            previous_ar[p]=d.araddr[p];previous_len[p]=(d.arlen>>(8*p))&255;
        }
        previous_stalled=d.arvalid & ~d.arready;
        if(d.cmd_valid && d.cmd_ready){ck(req<2,"extra request");start_at[req++]=t;}
        for(unsigned p=0;p<4;p++){
            const unsigned bit=1<<p;auto& s=m[p];
            if((d.arvalid&bit)&&!(d.arready&bit))s.arstall++;
            if(d.arvalid&d.arready&bit){
                uint32_t addr=d.araddr[p],n=((d.arlen>>(8*p))&255)+1;
                ck(n<=16 && (addr&4095)+16*n<=4096,"burst bound");
                bool matched=false;
                for(int h=0;h<2;h++)if(addr>=ACT[h] && addr<ACT[h]+688){
                    ck(p==0 && addr==ACT[h]+act_cursor[h] && act_cursor[h]+16*n<=688,"activation order");
                    act_cursor[h]+=16*n;matched=true;
                }
                if(!matched){
                    unsigned stage=matrix_for(addr);
                    ck(stage==(matrix_cursor[p]/SHARD)%3 && addr==MATRIX[stage]+p*SHARD+matrix_cursor[p]%SHARD &&
                       matrix_cursor[p]%SHARD+n*16<=SHARD,"wrong phase or weight shard");
                    phase_ars[stage][p]++;
                    matrix_cursor[p]+=n*16;
                }
                reads[p].push_back({addr,n,t+24});s.ar++;s.peak=std::max<unsigned>(s.peak,reads[p].size());
                ck(s.peak<=8,"outstanding read burst limit");
            }
            held_r[p]=(d.rvalid&bit)&&!(d.rready&bit);s.rstall+=held_r[p];
            if(d.rvalid&d.rready&bit){
                auto& r=reads[p].front();bool act=r.addr>=ACT[0];
                if(!s.first_r)s.first_r=t;s.last_r=t;s.rb++;s.act+=act;
                if(!act){phase_beats[matrix_for(r.addr)][p]++;if(!s.first_weight)s.first_weight=t;s.last_weight=t;}
                r.addr+=16;if(--r.n==0)reads[p].pop_front();
            }
        }
        aw_stall+=d.awvalid&&!d.awready;w_stall+=d.wvalid&&!d.wready;
        if(d.awvalid&&d.awready){
            ck(!have_aw&&!pending_b,"AW overlap");last_aw=d.awaddr;aw_len=d.awlen+1;slot=last_aw>=DST[1];have_aw=true;aw_total++;
            ck(aw_len<=16 && (last_aw&4095)+16*aw_len<=4096 && last_aw==DST[slot]+write_cursor[slot] && write_cursor[slot]+aw_len*16<=2560,"AW order");
        }
        if(d.wvalid&&d.wready){
            ck(d.wstrb==65535 && !pending_b,"write strobes");Word data;memcpy(data.data(),d.wdata,16);wbuf.emplace_back(data,d.wlast);
            if(!min_w)min_w=t;last_w=t;w_total++;
        }
        if(have_aw && wbuf.size()==aw_len){
            for(unsigned i=0;i<aw_len;i++){auto beat=wbuf.front();wbuf.pop_front();ck(beat.second==(i+1==aw_len),"WLAST");memcpy(&result[slot][write_cursor[slot]],beat.first.data(),16);write_cursor[slot]+=16;}
            committed_w[slot]=write_cursor[slot];
            if(!first_visible[slot])first_visible[slot]=t;last_visible[slot]=t;
            have_aw=false;pending_b=true;wdue=t+12;
        }
        if(d.bvalid&&d.bready){ck(pending_b,"B without burst");pending_b=false;b_total++;last_b[slot]=t;}
        if(ret_wait)ck(d.retire_valid && !d.fault,"retirement changed during backpressure");
        if(d.retire_valid && !d.retire_ready)ret_wait++;
        if(d.retire_valid && d.retire_ready){
            ret_wait=0;
            ck(!d.fault && !have_aw && !pending_b && wbuf.empty(),"retire/fault");
            for(const auto& q:reads)ck(q.empty(),"reads remaining");
            ck(uint32_t(d.logical_read)==688+3*SIZE && uint32_t(d.logical_write)==2560,"logical head0");
            if(pair)ck(uint32_t(d.logical_read>>32)==688+3*SIZE && uint32_t(d.logical_write>>32)==2560,"logical head1");
            ret_at[retire++]=t;
            if(retire==(pair?1u:2u)){
                for(int h=0;h<2;h++){stages[h].finish();ck(result[h]==final_gold[h] && write_cursor[h]==2560 && act_cursor[h]==688,"A53 final output mismatch or byte count");}
                for(int h=0;h<2;h++) {
                    auto& z=stages[h];std::cout<<"STAGE "<<h;
                    for(unsigned s=0;s<3;s++)std::cout<<" "<<z.first[s]<<" "<<z.last[s];
                    std::cout<<" "<<z.first_hidden<<" "<<z.last_hidden<<" "<<first_visible[h]<<" "<<last_visible[h]<<" "<<last_b[h]<<" "<<head_done[h]<<"\n";
                }
                for(int s=0;s<3;s++)for(int p=0;p<4;p++){
                    ck(phase_beats[s][p]==(pair?1u:2u)*SHARD/16,"phase R count");
                    std::cout<<"TRAFFIC "<<s<<" "<<p<<" "<<phase_ars[s][p]<<" "<<phase_beats[s][p]<<"\n";
                }
                std::cout<<"CONTENTION "<<blocked_hp2<<"\n";
                for(int p=0;p<4;p++)ck(matrix_cursor[p]==(pair?1u:2u)*3*SHARD,"weight traffic");
                ck(w_total==320 && aw_total==b_total,"write drain");
                std::cout<<"RESULT "<<pair<<" "<<mode<<" "<<t-start_at[0]<<" "<<start_at[0]<<" "<<ret_at[0]<<" "<<start_at[1]<<" "<<ret_at[1]<<" "<<min_w<<" "<<last_w<<" "<<aw_total<<" "<<w_total<<" "<<b_total<<" "<<aw_stall<<" "<<w_stall<<"\n";
                for(int p=0;p<4;p++){const auto& s=m[p];std::cout<<"HP "<<p<<" "<<s.ar<<" "<<s.rb<<" "<<s.act<<" "<<s.arstall<<" "<<s.rstall<<" "<<s.first_r<<" "<<s.last_r<<" "<<s.first_weight<<" "<<s.last_weight<<" "<<s.peak<<"\n";}
                return 0;
            }
        }
        tick(d);
    }
    throw std::runtime_error("command timed out");
}catch(const std::exception& ex){std::cerr<<ex.what()<<std::endl;return 1;}
