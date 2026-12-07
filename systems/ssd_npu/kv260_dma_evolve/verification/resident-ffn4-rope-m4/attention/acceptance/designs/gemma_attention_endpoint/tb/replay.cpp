#include "Vgemma_attention_endpoint_tb.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <fstream>
#include <filesystem>
#include <iostream>
#include <map>
#include <random>
#include <stdexcept>
#include <vector>
using u32=uint32_t;
using Beat=std::array<u32,4>;
using Words=std::vector<u32>;
namespace fs=std::filesystem;
static void require(bool b,const std::string &why){if(!b)throw std::runtime_error(why);}
static Words load(const fs::path &p){
    std::ifstream f(p,std::ios::binary|std::ios::ate);
    require(f.good(),"missing "+p.string());size_t n=f.tellg();require(n%4==0,"word file");
    Words r(n/4);f.seekg(0);f.read(reinterpret_cast<char*>(r.data()),n);return r;
}
static u32 physical(int layer,int key){
    u32 base=0;for(int i=0;i<layer;i++)base+=(i%6==5)?32768:512;
    return 0x30000000+(base+((layer%6==5)?key:(key%512)))*1024;
}
struct Harness{
    Vgemma_attention_endpoint_tb d;
    std::mt19937 rand{97023};
    size_t cycles=0;
    void tick(){d.clk=1;d.eval();d.clk=0;d.eval();cycles++;}
    Harness(){d.clk=0;d.resetn=0;d.eval();tick();d.resetn=1;}
    enum Error {OK,DESCRIPTOR,BAD_QUERY,READ_ERR,LAST_B_ERR,PV_OVERFLOW};
    void run(const fs::path& folder,const std::string& name,int layer,Error err=OK){
        const auto raw=load(folder/(name+".bin")),gold=load(folder/(name+".gold"));
        int pos=raw[0],all_first=raw[1],history=raw[2],first=layer%6==5?0:std::max(0,pos-511);
        require(raw[3]==u32(layer%6!=5)&&raw.size()==size_t(4+1024+256*history)&&gold.size()==1024,"case header");
        const u32 query=0x10000000,dst=0x18000000;
        std::map<u32,Beat> mem;
        std::vector<u32> order;
        for(int b=0;b<256;b++){
            Beat beat;std::copy_n(raw.begin()+4+4*b,4,beat.begin());mem[query+16*b]=beat;order.push_back(query+16*b);
        }
        if(err==BAD_QUERY)mem[query][0]=0x7f800000;
        if(err==PV_OVERFLOW) for(int b=0;b<256;b++)mem[query+16*b].fill(0);
        // Simulate persistent cache contents with chronological stores that overwrite the sliding ring.
        for(int j=0;j<history;j++)for(int b=0;b<64;b++){
            auto address=physical(layer,all_first+j)+16*b;Beat beat;
            std::copy_n(raw.begin()+4+1024+256*j+4*b,4,beat.begin());
            if(err==PV_OVERFLOW){
                beat.fill(0);
                if(b==1)beat[0]=0x7bff0000; // dimension four becomes nonfinite after the first output beat
            }
            mem[address]=beat;
        }
        for(int k=first;k<=pos;k++)for(int b=0;b<64;b++)order.push_back(physical(layer,k)+16*b);
        d.cmd_valid=1;d.cmd_op=11;d.cmd_head=0;d.cmd_layer=layer;d.cmd_width=256;d.cmd_rows=4;
        d.cmd_position=pos;d.cmd_first_key=first+(err==DESCRIPTOR);
        d.cmd_visible_keys=pos-first+1;d.cmd_index=271;d.cmd_epoch=848;
        d.cmd_src0=query;d.cmd_src1=0x30000000;d.cmd_dst=dst;d.retire_ready=0;
        d.rsp_valid=0;d.mem_ready=0;d.bram_grant=0;d.eval();require(d.cmd_ready,"not idle");tick();d.cmd_valid=0;
        bool pending=false,pending_error=false,pending_write=false;
        Beat response{};size_t requests=0,writes=0,read_ack=0,write_ack=0,bram_wait=0,scalars=0,high_water=0;
        size_t begin=cycles;int delay=0,retire_stall=0;bool held=false;
        for(int i=0;i<20000000;i++){
            d.mem_ready=rand()%6!=0;
            // 13 clocks out of every 64 withhold the independent BRAM read grant.
            d.bram_grant=((i%64)>=13) && rand()%4!=0;
            d.retire_ready=retire_stall>=4;d.rsp_valid=pending&&delay==0;d.rsp_error=pending_error;
            std::copy(response.begin(),response.end(),&d.rsp_data[0]);d.eval();
            if(d.probe_bram_wait)bram_wait++;
            if(d.probe_scalar)scalars++;
            high_water=std::max(high_water,size_t(d.probe_fifo_fill));
            if(held)require(d.retire_valid,"completion withdrawn");
            if(d.retire_valid){
                require(!d.mem_valid&&!pending,"premature retire");
                require(d.retire_fault==(err!=OK),"wrong completion "+name);
                require(d.retire_epoch==848&&d.retire_index==271&&d.retire_position==pos,"wrong tag");
                require(d.retire_read_bytes==read_ack*16&&d.retire_write_bytes==write_ack*16,"wrong byte counters");
                held=true;retire_stall++;
                if(d.retire_ready){
                    if(err==OK){
                        require(requests==order.size()&&writes==256&&scalars==requests*4&&bram_wait>0,"traffic counts");
                        for(unsigned j=0;j<1024;j++){
                            if(mem.at(dst+(j/4)*16)[j%4]!=gold[j])
                                throw std::runtime_error("A53 mismatch "+name+" index "+std::to_string(j));
                        }
                    }
                    if(err==DESCRIPTOR)require(requests==0&&!writes,"invalid request had side effects");
                    if(err==READ_ERR)require(requests==6&&!writes,"read error leaked access");
                    if(err==LAST_B_ERR)require(writes==256&&write_ack==255,"failed B retired early");
                    if(err==BAD_QUERY)require(requests>0&&!writes,"core fault leaked output");
                    if(err==PV_OVERFLOW)require(requests==order.size()&&writes==1&&write_ack==1,
                        "nonfinite output did not drain the finite prefix");
                    std::cout<<"{\"case\":\""<<name<<"\",\"fault_test\":"<<err<<",\"cycles\":"<<cycles-begin
                             <<",\"reads\":"<<requests<<",\"writes\":"<<writes<<",\"bram_wait\":"<<bram_wait
                             <<",\"fifo_peak\":"<<high_water<<",\"compared_f32\":"<<(err==OK?1024:0)<<"}";
                    tick();return;
                }
            }
            if(d.rsp_valid&&d.rsp_ready){
                pending=false;if(!pending_error){if(pending_write)write_ack++;else read_ack++;}
            }
            if(delay)delay--;
            if(d.mem_valid&&d.mem_ready){
                require(!pending,"multiple outstanding");pending=true;delay=rand()%5;
                pending_write=d.mem_write;pending_error=false;
                if(d.mem_write){
                    require(requests==order.size()&&writes<256&&d.mem_addr==dst+16*writes,"write order");
                    Beat w;std::copy_n(&d.mem_wdata[0],4,w.begin());
                    pending_error=err==LAST_B_ERR&&writes==255;
                    if(!pending_error)mem[d.mem_addr]=w;writes++;
                }else{
                    require(requests<order.size()&&d.mem_addr==order[requests],"read order "+name);
                    response=mem.at(d.mem_addr);pending_error=err==READ_ERR&&requests==5;requests++;
                }
            }
            tick();
        }
        throw std::runtime_error("timeout "+name+" reads "+std::to_string(requests)+" writes "+std::to_string(writes));
    }
};
int main(int argc,char **argv){
    try{require(argc==2,"cases directory");Harness t;std::cout<<"{ \"runs\":[";
        auto run=[&](const std::string& s,int l,Harness::Error e=Harness::OK){t.run(argv[1],s,l,e);std::cout.flush();};
        for(int l=0;l<18;l++){
            if(l)std::cout<<",";
            run("short-l"+std::to_string(l)+"-g1-p6",l);std::cout<<",";
            run("storage-l"+std::to_string(l)+"-g1-p28",l);
        }
        for(int l:{4,5})for(int limit:{512,788}){
            std::cout<<",";run("periodic-l"+std::to_string(l)+"-n"+std::to_string(limit),l);
        }
        for(auto e:{Harness::DESCRIPTOR,Harness::READ_ERR,Harness::BAD_QUERY,Harness::LAST_B_ERR,Harness::PV_OVERFLOW}){
            std::cout<<",";run("short-l4-g1-p6",4,e);
        }
        std::cout<<",";run("short-l4-g1-p6",4);
        require(t.d.aw_first_count&&t.d.w_first_count,"missing AXI split coverage");
        std::cout<<"],\"aw_first\":"<<t.d.aw_first_count<<",\"w_first\":"<<t.d.w_first_count<<",\"seed\":97023}\n";
    }catch(const std::exception&e){std::cerr<<e.what()<<"\n";return 1;}
}
