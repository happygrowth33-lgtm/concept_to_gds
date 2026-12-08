// Replay op17 (and shared op16) on the resident four-port endpoint. Weights are
// served in place from the packed projection arena; every score, hidden Q8
// block and written word is compared with the native A53 capture.
#include "Vgemma_resident_head.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

using DUT = Vgemma_resident_head;
using Bytes = std::vector<uint8_t>;
using Beat = std::array<uint32_t,4>;
static void check(bool condition, const std::string& message) {
    if (!condition) throw std::runtime_error(message);
}
static Bytes file(const std::string& name, size_t size) {
    std::ifstream f(name, std::ios::binary | std::ios::ate);
    check(bool(f), name);
    Bytes data(f.tellg());
    f.seekg(0); f.read(reinterpret_cast<char*>(data.data()), data.size());
    check(bool(f) && data.size()==size, name+" size");
    return data;
}
static void tick(DUT& d) { d.clk=1;d.eval();d.clk=0;d.eval(); }

// Same resident address map as the full-device acceptance fixture.
constexpr uint32_t PROJ=0x01000000, ACT=0x20003000, DST=0x2000f000, MATRIX=1392640, SHARD=MATRIX/4;
struct Arena {
    const uint8_t* data=nullptr; size_t size=0;
    explicit Arena(const std::string& path) {
        int fd=open(path.c_str(),O_RDONLY); struct stat st{};
        check(fd>=0 && fstat(fd,&st)==0, path);
        size=st.st_size;
        data=static_cast<const uint8_t*>(mmap(nullptr,size,PROT_READ,MAP_PRIVATE,fd,0));
        close(fd); check(data!=MAP_FAILED,"map arena");
    }
};
struct Case {
    std::string name; unsigned op,layer,width,rows; uint32_t src1,src2;
    Bytes act,gate,up,hidden,down;
};
struct Burst {uint32_t addr; unsigned n, accepted; bool first;};
enum class Fault {good, descriptor, activation, gate, up, down, write, scale};
static const char* fault_name[]={"good","descriptor","activation","gate","up","down","write","scale"};
// Finite Q8 records whose GEGLU product exceeds the largest binary16 block scale.
static uint8_t huge(uint32_t offset) { const unsigned i=offset%34; return i==0?0xff:i==1?0x7b:0x7f; }
static unsigned row_id(const DUT& d,unsigned p) {
    unsigned bit=p*18, i=bit/32, sh=bit%32;
    uint64_t bits=d.trace_id[i];
    if (sh+18>32) bits |= uint64_t(d.trace_id[i+1])<<32;
    return (bits>>sh)&0x3ffff;
}

struct Result {unsigned cycles; std::array<std::array<unsigned,4>,3> stream{}; unsigned act_bytes=0;};

static Result run(DUT& d, const Arena& arena, const Case& c, Fault fault, bool stalls, unsigned serial,
                  int flip_stream, std::ostream& log) {
    const std::string timing=std::getenv("FFN_TIMING") ? std::getenv("FFN_TIMING") : "";
    const bool timed=!timing.empty(), hostile=timing=="hostile24";
    check(!timed || timing=="lat24" || hostile,"unknown FFN_TIMING");
    const unsigned position=!timed ? 17 : c.name.find("decode")!=std::string::npos ? 6 :
                            c.layer==17 ? 5 : unsigned(c.name.back()-'0');
    const bool ffn=c.op==17;
    const unsigned act_size=c.act.size();
    const unsigned weights=ffn ? MATRIX : c.width/32*34*c.rows;
    // Stream bases in DDR: gate, up, down for op17; one matrix for op16.
    const std::array<uint32_t,3> base={PROJ+c.src1, PROJ+c.src1+MATRIX, PROJ+c.src2};
    const unsigned streams=ffn?3:1, span=weights/4;
    const Bytes& result=ffn ? c.down : c.gate;
    std::array<std::deque<Burst>,4> reads;
    std::array<std::array<uint32_t,4>,3> next{};
    for(unsigned s=0;s<streams;s++) for(unsigned p=0;p<4;p++) next[s][p]=base[s]+p*span;
    std::array<unsigned,4> ar_addr{},ar_len{};
    std::array<std::array<unsigned,4>,3> scored{};
    Result out{};
    uint32_t act_addr=ACT;
    unsigned ar_count=0, aw_count=0, b_count=0, w_bytes=0, read_bytes=0, hidden_seen=0;
    std::array<bool,4> rheld{},arheld{};
    bool have_aw=false, hold_aw=false, hold_w=false, response_pending=false, response_held=false;
    unsigned b_due=0,r_first=0,r_last=0,r_errors=0,b_errors=0,min_r=~0u,max_r=0,min_b=~0u,max_b=0;
    std::array<uint32_t,4> rd_xor{}; uint32_t wr_xor=0;
    unsigned aw_address=0,aw_length=0,held_addr=0,held_len=0;
    Beat held_data{}; bool held_last=false;
    std::deque<std::pair<Beat,bool>> data;
    Bytes output(result.size()+32,0xa5);
    auto classify=[&](uint32_t a)->int {
        for(unsigned s=0;s<streams;s++) if(a>=base[s] && a<base[s]+weights) return s;
        return -1;
    };
    d.arready=0;d.rvalid=0;d.rlast=0;d.rresp=0;
    d.awready=0;d.wready=0;d.bvalid=0;d.bresp=0;d.retire_ready=0;
    d.cmd_valid=1;d.cmd_op=c.op;d.cmd_index=serial&1023;d.cmd_epoch=3;d.cmd_position=position;
    d.cmd_width=c.width;d.cmd_rows=c.rows;d.cmd_src0=ACT;d.cmd_src1=base[0];d.cmd_src2=ffn?base[2]:0;
    // An invalid descriptor aliases the destination with the down matrix (op17) or the weights (op16).
    d.cmd_dst=fault==Fault::descriptor ? (ffn?base[2]+MATRIX-16:base[0]) : DST;
    d.eval();check(d.cmd_ready,"not idle");tick(d);d.cmd_valid=0;
    for(unsigned cycle=0;cycle<4000000;cycle++) {
        d.arready=d.rvalid=d.rlast=d.rresp=0;
        for(unsigned p=0;p<4;p++) {
            if(hostile ? (cycle+13*p)%47>=23 : !stalls || (cycle+11*p)%9!=2) d.arready|=1u<<p;
            if(reads[p].empty() || (timed && cycle<reads[p].front().accepted+24)) continue;
            if(!rheld[p] && (hostile ? (cycle+7*p)%61<25 : stalls && (cycle+11*p)%13==5)) continue;
            auto burst=reads[p].front();
            const bool act=burst.addr>=ACT && burst.addr<ACT+act_size;
            if(fault==Fault::scale) {
                // Activation and every weight row carry scale 65504 and code 127.
                const int s=classify(burst.addr);
                uint8_t beat[16];
                for(unsigned i=0;i<16;i++) {
                    const uint32_t o=act ? burst.addr-ACT+i : burst.addr-base[s<0?0:s]+i;
                    beat[i]=act && o>=680 ? 0 : huge(o);
                }
                memcpy(&d.rdata[4*p],beat,16);
            } else if(act) memcpy(&d.rdata[4*p], &c.act[burst.addr-ACT],16);
            else {
                check(burst.addr>=PROJ && burst.addr-PROJ+16<=arena.size,"read outside arena");
                memcpy(&d.rdata[4*p], arena.data+(burst.addr-PROJ),16);
                const int s=classify(burst.addr);
                if(flip_stream==s && burst.addr==base[s]+p*span+4096) d.rdata[4*p]^=0x00010000;
                if((fault==Fault::gate && s==0 && burst.addr==base[0]+1*span+32) ||
                   (fault==Fault::up && s==1 && burst.addr==base[1]+2*span+4096) ||
                   (fault==Fault::down && s==2 && burst.addr==base[2]+3*span+8192)) d.rresp|=2u<<(2*p);
            }
            d.rvalid|=1u<<p;
            if(burst.n==1) d.rlast|=1u<<p;
            if(fault==Fault::activation && burst.addr==ACT+32) d.rresp|=2u<<(2*p);
        }
        d.awready=hostile ? cycle%43<3 : !stalls || cycle%19==3;
        d.wready=hostile ? cycle%29<8 : !stalls || cycle%7!=1;
        d.bvalid=response_pending && cycle>=b_due && (response_held || (hostile ? cycle%31<4 : !stalls || cycle%13==0));
        d.bresp=fault==Fault::write?2:0;d.eval();
        if(d.retire_valid) {
            check(bool(d.retire_fault)==(fault!=Fault::good),"unexpected fault state");
            check(d.retire_index==(serial&1023) && d.retire_epoch==3 && d.retire_position==position && d.retire_token_id==0,"retire metadata");
            check(read_bytes==d.retire_read_bytes && w_bytes==d.retire_write_bytes,"retire byte counts");
            for(auto& q:reads) check(q.empty(),"pending read at retire");
            check(!response_pending && !have_aw && data.empty() && aw_count==b_count,"retired before B");
            if(fault==Fault::good) {
                check(r_first==ar_count && r_last==ar_count && !r_errors && !b_errors,"read/write responses");
                check(w_bytes==result.size() && read_bytes==act_size+streams*weights,"total bytes");
                check(std::equal(result.begin(),result.end(),output.begin()+16),"dense F32 mismatch");
                for(unsigned s=0;s<streams;s++) for(unsigned p=0;p<4;p++) {
                    check(out.stream[s][p]==span,"stream "+std::to_string(s)+" not striped on port "+std::to_string(p));
                    check(scored[s][p]==(ffn?(s==2?160u:512u):c.rows/4),"missing scores");
                }
                check(out.act_bytes==act_size && hidden_seen==(ffn?64u:0u),"activation or hidden count");
            } else if(fault==Fault::write) check(w_bytes==256 && b_count==1,"failed B did not stop");
            else if(fault==Fault::scale) {
                // Gate and up were read completely; the fault precedes any down read or write.
                check(!w_bytes && read_bytes==act_size+2*MATRIX && hidden_seen==0,"scale overflow escaped");
                for(unsigned p=0;p<4;p++) check(out.stream[0][p]==span && out.stream[1][p]==span && !out.stream[2][p],"scale overflow reads");
            }
            else check(!w_bytes && (fault!=Fault::descriptor || !read_bytes),"fault transferred data");
            check(std::all_of(output.begin(),output.begin()+16,[](auto x){return x==0xa5;}) &&
                  std::all_of(output.end()-16,output.end(),[](auto x){return x==0xa5;}),"red zone");
            for(unsigned i=0;i<3;i++){tick(d);check(d.retire_valid && !d.cmd_ready,"retire stall");}
            d.retire_ready=1;tick(d);d.retire_ready=0;
            out.cycles=cycle;
            log<<c.name<<","<<c.op<<","<<c.layer<<","<<(timed?timing:stalls?"stalls":"normal")<<","<<fault_name[int(fault)]<<","
               <<cycle<<","<<read_bytes<<","<<w_bytes<<","<<ar_count<<","<<aw_count;
            for(unsigned s=0;s<3;s++) for(unsigned p=0;p<4;p++) log<<","<<out.stream[s][p];
            if(timed) {
                log<<","<<position<<","<<r_first<<","<<r_last<<","<<b_count<<","<<r_errors<<","<<b_errors
                   <<","<<(r_first?min_r:0)<<","<<max_r<<","<<(b_count?min_b:0)<<","<<max_b;
                for(auto value:rd_xor) log<<","<<value;
                log<<","<<wr_xor;
            }
            log<<std::endl;
            return out;
        }
        for(unsigned p=0;p<4;p++) {
            unsigned bit=1u<<p, addr=d.araddr[p],n=((d.arlen>>(p*8))&255)+1;
            if(arheld[p]) check((d.arvalid&bit) && addr==ar_addr[p] && n==ar_len[p],"unstable AR");
            arheld[p]=(d.arvalid&bit) && !(d.arready&bit);ar_addr[p]=addr;ar_len[p]=n;
            if((d.arvalid&d.arready)&bit) {
                check(n<=16 && (addr&4095)+n*16<=4096 && ((d.arsize>>(3*p))&7)==4 && ((d.arburst>>(2*p))&3)==1,"AR shape");
                if(addr>=ACT && addr<ACT+act_size) {
                    check(p==0 && addr==act_addr && act_addr+n*16<=ACT+act_size,"activation AR");
                    act_addr+=n*16;
                } else {
                    const int s=classify(addr);
                    check(s>=0 && act_addr==ACT+act_size,"weight AR outside the command's matrices");
                    // Each port walks only its own quarter of each matrix, in gate, up, down order.
                    check(addr==next[s][p] && addr+16*n<=base[s]+(p+1)*span,"weight AR not in port shard");
                    if(s>0) for(unsigned q=0;q<4;q++) check(out.stream[s-1][q]==span,"stream order");
                    next[s][p]+=n*16;
                }
                reads[p].push_back({addr,n,cycle,true});ar_count++;
            }
            rheld[p]=(d.rvalid&bit) && !(d.rready&bit);
            if((d.rvalid&d.rready)&bit) {
                auto& b=reads[p].front();
                if(b.first) {unsigned latency=cycle-b.accepted; min_r=std::min(min_r,latency);max_r=std::max(max_r,latency);r_first++;b.first=false;}
                r_last+=b.n==1; r_errors+=((d.rresp>>(2*p))&3)!=0;
                for(unsigned i=0;i<4;i++) rd_xor[p]^=d.rdata[4*p+i];
                if(b.addr>=ACT && b.addr<ACT+act_size) out.act_bytes+=16; else out.stream[classify(b.addr)][p]+=16;
                b.addr+=16;read_bytes+=16;
                if(--b.n==0) reads[p].pop_front();
            }
            if(d.trace_valid&bit) {
                const unsigned s=ffn?d.ffn_phase:0, id=row_id(d,p), shard=ffn?(s==2?160:512):c.rows/4;
                check(s<streams && id==p*shard+scored[s][p]++,"row tag");
                const Bytes& ref=!ffn?c.gate:s==0?c.gate:s==1?c.up:c.down;
                uint32_t want;memcpy(&want,&ref[4*id],4);
                if(fault==Fault::good || fault==Fault::write)
                    check(want==d.trace_score[p],"native score mismatch, stream "+std::to_string(s)+" row "+std::to_string(id));
            }
        }
        if(d.ffn_hidden_valid) {
            check(ffn && d.ffn_phase==1 && d.ffn_hidden_index==hidden_seen && hidden_seen<64,"hidden order");
            if(fault==Fault::good || fault==Fault::write)
                check(!memcmp(d.ffn_hidden_block,&c.hidden[34*hidden_seen],34),"native Q8 hidden mismatch, block "+std::to_string(hidden_seen));
            hidden_seen++;
        }
        if(hold_aw) check(d.awvalid && d.awaddr==held_addr && d.awlen==held_len,"unstable AW");
        if(hold_w) check(d.wvalid && d.wlast==held_last && d.wstrb==0xffff && !memcmp(held_data.data(),d.wdata,16),"unstable W");
        hold_aw=d.awvalid && !d.awready;held_addr=d.awaddr;held_len=d.awlen;
        hold_w=d.wvalid && !d.wready;held_last=d.wlast;memcpy(held_data.data(),d.wdata,16);
        if(d.awvalid && d.awready) {
            check(!have_aw && !response_pending,"overlapping writes");
            have_aw=true;aw_address=d.awaddr;aw_length=d.awlen+1;aw_count++;
            check(d.awsize==4 && d.awburst==1 && aw_length<=16 && (aw_address&4095)+aw_length*16<=4096 &&
                  aw_address>=DST && aw_address+16*aw_length<=DST+result.size(),"write bounds");
        }
        if(d.wvalid && d.wready) {
            check(d.wstrb==0xffff && !response_pending,"invalid W");Beat value;
            memcpy(value.data(),d.wdata,16);for(auto word:value) wr_xor^=word;data.emplace_back(value,d.wlast);w_bytes+=16;
        }
        if(have_aw && data.size()==aw_length) {
            check(aw_address==DST+w_bytes-16*aw_length,"write ordering");
            for(unsigned i=0;i<aw_length;i++){
                check(data[i].second==(i+1==aw_length),"WLAST");
                memcpy(&output[16+aw_address-DST+i*16],data[i].first.data(),16);
            }
            data.clear();have_aw=false;response_pending=true;b_due=cycle+(timed?12:1);
        }
        response_held=d.bvalid && !d.bready;
        if(d.bvalid && d.bready) {check(response_pending,"B without AW/W");unsigned latency=cycle-b_due+(timed?12:1);min_b=std::min(min_b,latency);max_b=std::max(max_b,latency);
            b_count++;b_errors+=d.bresp!=0;response_pending=false;}
        tick(d);
    }
    throw std::runtime_error("timeout");
}

int main(int argc,char**argv) {
    try {
        check(argc>=4,"usage: ffn ARENA FIXTURES normal|stalls [case-prefix]");
        const Arena arena(argv[1]);
        const std::string root=argv[2], mode=argv[3], prefix=argc>4?argv[4]:"";
        check(mode=="normal" || mode=="stalls","mode");
        const bool stalls=mode=="stalls";
        int flip=-1;
        if(const char* m=std::getenv("FLIP_WEIGHT_STREAM")) flip=std::stoi(m);
        std::vector<Case> cases;
        std::ifstream list(root+"/cases.tsv");
        for(std::string line;std::getline(list,line);) {
            std::istringstream in(line); Case c;
            check(bool(in>>c.name>>c.op>>c.layer>>c.width>>c.rows>>c.src1>>c.src2),"case list");
            if(c.name.compare(0,prefix.size(),prefix) || (std::getenv("FFN_TIMING") && c.op!=17)) continue;
            const std::string path=root+"/"+c.name+"/";
            if(c.op==17) {
                check(c.width==640 && c.rows==640,"op17 shape");
                c.act=file(path+"act.bin",688);c.gate=file(path+"gate.bin",8192);c.up=file(path+"up.bin",8192);
                c.hidden=file(path+"hidden.bin",2176);c.down=file(path+"down.bin",2560);
            } else {
                c.act=file(path+"act.bin",(c.width/32*34+15)/16*16);c.gate=file(path+"gate.bin",4*c.rows);
            }
            cases.push_back(std::move(c));
        }
        check(!cases.empty(),"no cases selected");
        DUT d;d.clk=0;d.resetn=0;d.eval();tick(d);tick(d);d.resetn=1;d.eval();
        check(d.capability==0x48455801 && d.body_capability==0x42505204u,"endpoint capabilities");
        std::cout<<"case,op,layer,mode,fault,cycles,read_bytes,write_bytes,ar_bursts,aw_bursts";
        for(const char* s:{"gate","up","down"}) for(unsigned p=0;p<4;p++) std::cout<<","<<s<<"_hp"<<p;
        if(std::getenv("FFN_TIMING")) std::cout<<",position,first_r,rlast,b_responses,r_errors,b_errors,min_first_r,max_first_r,min_b,max_b,read_xor0,read_xor1,read_xor2,read_xor3,write_xor";
        std::cout<<"\n";
        unsigned serial=0;
        bool faults_done=false;
        for(const Case& c:cases) {
            // The same instance takes every fault, then must still produce exact results.
            if(c.op==17 && !faults_done && flip<0) {
                for(auto f:{Fault::descriptor,Fault::activation,Fault::gate,Fault::up,Fault::down,Fault::write,Fault::scale})
                    run(d,arena,c,f,stalls,++serial,-1,std::cout);
                faults_done=true;
            }
            run(d,arena,c,Fault::good,stalls,++serial,flip,std::cout);
        }
    }catch(const std::exception& err){std::cerr<<err.what()<<std::endl;return 1;}
}
