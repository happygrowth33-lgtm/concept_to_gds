#include "Vjoined_tb.h"
#include <array>
#include <cstring>
#include <deque>
#include <fstream>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>
using Bytes=std::vector<unsigned char>;
using Word=std::array<unsigned,4>;
using Device=Vjoined_tb;
void ck(bool condition,const std::string& reason){if(!condition) throw std::runtime_error(reason);}
Bytes file(const std::string& name){std::ifstream f(name,std::ios::binary);ck(bool(f),name);return Bytes(std::istreambuf_iterator<char>(f),{});}
struct Read{unsigned addr,remaining,due;};
struct Cut{
    std::map<unsigned,Bytes> memory;
    Bytes expected[2],received[2];
    unsigned dest[2],first,pc,rb=0,wb=0,b=0;
    const unsigned char* get(unsigned addr)const{
        auto it=memory.upper_bound(addr);ck(it!=memory.begin(),"unmapped address");--it;
        ck(addr-it->first+16<=it->second.size(),"read bounds");return it->second.data()+addr-it->first;
    }
    void start(Device& d,const std::string& dir,unsigned cycle){
        memory.clear();first=cycle;pc=d.cmd_index;rb=wb=b=0;
        for(unsigned h=0;h<2;h++){
            auto stem=std::to_string(pc)+"-"+std::to_string(h);
            unsigned act=h?d.cmd_second_src0:d.cmd_src0;
            dest[h]=h?d.cmd_second_dst:d.cmd_dst;
            ck(act==0x20003000+h*0x16000,"scratch activation resolved");
            memory[act]=file(dir+"/a"+stem);
            expected[h]=file(dir+"/y"+stem);received[h].clear();
        }
        for(unsigned s=0;s<(pc==30?3u:1u);s++){
            unsigned address=s==2?d.cmd_src2:d.cmd_src1+s*1392640;
            memory[address]=file(dir+"/w"+std::to_string(pc)+"-"+std::to_string(s));
        }
    }
    void finish(unsigned cycle){
        ck(expected[0]==received[0] && expected[1]==received[1],"captured A53 output pc="+std::to_string(pc));
        unsigned bytes=0;for(auto& span:memory) bytes+=span.second.size();
        ck(rb*16==bytes && wb*16==expected[0].size()+expected[1].size(),"cut physical traffic");
        std::cout<<"CUT "<<pc<<" "<<cycle-first<<" "<<rb*16<<" "<<wb*16<<" "<<b<<" "<<wb*4<<"\n";
    }
};
void tick(Device& d){d.clk=1;d.eval();d.clk=0;d.eval();}
int main(int argc,char** argv)try{
    ck(argc==3,"fixture_dir mode");const std::string dir=argv[1];bool stalls=std::stoi(argv[2]);
    Device d;d.clk=0;d.resetn=0;d.begin_valid=d.token_valid=0;d.eval();tick(d);tick(d);d.resetn=1;
    unsigned base[]={0x01000000,0x09000000,0x10000000,0x20000000,0x30000000,0x38000000,0x40000000};
    std::memcpy(d.begin_bases,base,sizeof(base));d.begin_epoch=d.token_epoch=9;d.pair_scratch=0x20016000;
    d.result_ready=1;d.rresp=d.bresp=d.mock_fault=d.mock_stale=d.commit_fault=0;d.mock_token=9079;
    unsigned sent=0,answers=0,first_ok=0,commits=0,commit_age=0;
    std::array<std::deque<Read>,4> reads;
    std::array<bool,4> held{};
    Cut cut{};bool active=false,have_aw=false,have_b=false;
    unsigned awaddr=0,len=0,bdue=0;std::deque<std::pair<Word,bool>> ws;
    for(unsigned t=1;t<450000;t++){
        d.begin_valid=sent==0;d.token_valid=sent==answers && (sent==1 || sent==2);
        d.token_pair=sent==1;d.token_position=sent==1?0:2;d.token_id=sent==1?2:9079;d.token_second_id=818;d.token_gather=1;
        d.arready=d.rvalid=d.rlast=0;
        for(unsigned p=0;p<4;p++){
            bool blocked=stalls && p==2 && t%509<103;
            if(!blocked && (!stalls || (t+11*p)%9!=2)) d.arready|=1<<p;
            if(reads[p].empty() || reads[p].front().due>t || (!held[p] && (blocked || (stalls&&(t+11*p)%13==5))))continue;
            const auto& q=reads[p].front();
            std::memcpy(&d.rdata[p*4],cut.get(q.addr),16);d.rvalid|=1<<p;if(q.remaining==1)d.rlast|=1<<p;
        }
        d.awready=!stalls || t%19==3;d.wready=!stalls || t%7!=1;d.bvalid=have_b && t>=bdue;
        d.commit_done=d.kv_commit && commit_age==3;d.eval();
        if(d.begin_valid && d.begin_ready || d.token_valid && d.token_ready)sent++;
        if(d.first_published)first_ok++;
        if(d.kv_commit){
            ck(d.kv_commit_one==(commits==1),"commit prefix order");
            if(d.commit_done){commits++;commit_age=0;}else commit_age++;
        }
        if(d.cmd_valid && d.cmd_ready){
            ck(d.cmd_epoch==9,"one session epoch");
            if(d.cmd_op==11)ck(d.cmd_visible_keys==d.cmd_position+1,"visible prefix");
            std::cout<<"CMD "<<d.cmd_position<<" "<<d.cmd_index<<" "<<unsigned(d.cmd_shared)<<" "<<unsigned(d.cmd_op)<<" "<<unsigned(d.cmd_epoch)<<"\n";
            if(d.real_cut){ck(!active,"overlap");cut.start(d,dir,t);active=true;}
        }
        for(unsigned p=0;p<4;p++){
            const unsigned bit=1<<p;
            if(d.arvalid & d.arready & bit){
                auto address=d.araddr[p];unsigned count=((d.arlen>>(8*p))&255)+1;
                ck(active && count<=16 && (address&4095)+count*16<=4096,"burst");reads[p].push_back({address,count,t+24});
                ck(reads[p].size()<=8,"read credit");
            }
            held[p]=(d.rvalid&bit) && !(d.rready&bit);
            if(d.rvalid & d.rready & bit){auto &q=reads[p].front();q.addr+=16;++cut.rb;if(--q.remaining==0)reads[p].pop_front();}
        }
        if(d.awvalid && d.awready){ck(active && !have_aw && !have_b,"AW overlap");have_aw=true;awaddr=d.awaddr;len=d.awlen+1;}
        if(d.wvalid && d.wready){ck(d.wstrb==65535 && !have_b,"W strobe");Word w;std::memcpy(w.data(),d.wdata,16);ws.push_back({w,d.wlast});cut.wb++;}
        if(have_aw && ws.size()==len){
            unsigned h=awaddr>=cut.dest[1];ck(awaddr==cut.dest[h]+cut.received[h].size(),"output order");
            for(unsigned i=0;i<len;i++){auto w=ws.front();ws.pop_front();ck(w.second==(i+1==len),"WLAST");
                auto bytes=reinterpret_cast<const unsigned char*>(w.first.data());cut.received[h].insert(cut.received[h].end(),bytes,bytes+16);}
            have_aw=false;have_b=true;bdue=t+12;
        }
        if(d.bvalid && d.bready){have_b=false;cut.b++;}
        if(d.real_cut && d.retire_valid && d.retire_ready){
            ck(!d.retire_fault && !have_b && !have_aw && ws.empty(),"premature/faulted endpoint");
            for(auto& q:reads)ck(q.empty(),"outstanding R");
            cut.finish(t);active=false;
        }
        if(d.result_valid && d.result_ready){
            ck(d.result_status==0,"decoder result fault at pc="+std::to_string(d.cmd_index));
            if(answers==0)ck(d.result_is_begin,"begin response");
            if(answers){ck(d.result_has_token && d.result_token_id==9079,"fixture gather");
                ck(commits==2 && first_ok==1,"public commit count");}
            if(++answers==3){std::cout<<"DONE "<<d.issued_commands<<" "<<d.retired_commands<<" "<<d.stale_completions<<"\n";return 0;}
        }
        tick(d);
    }
    throw std::runtime_error("timeout pc "+std::to_string(d.cmd_index)+" state "+std::to_string(d.kv_commit));
}catch(const std::exception& ex){std::cerr<<ex.what()<<"\n";return 1;}
