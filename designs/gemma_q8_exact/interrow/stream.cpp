#include "Vstream_top.h"
#include <array>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using Bytes=std::vector<uint8_t>;
static void need(bool ok,const std::string& msg){if(!ok)throw std::runtime_error(msg);}
static Bytes read_bytes(const std::string& name){
    std::ifstream f(name,std::ios::binary|std::ios::ate);need(f.good(),name);
    Bytes b(static_cast<size_t>(f.tellg()));f.seekg(0);f.read(reinterpret_cast<char*>(b.data()),b.size());
    need(f.good(),name);return b;
}
static uint32_t bits(float x){uint32_t v;std::memcpy(&v,&x,4);return v;}
static void reset(Vstream_top& d){
    d.clk=0;d.start=0;d.resetn=0;d.valid=0;d.result_ready=0;d.beat_error=0;
    d.eval();d.clk=1;d.eval();d.clk=0;d.eval();need(!d.result_valid,"pending result after reset");
    d.resetn=1;d.eval();
}

static void stream(const std::string& root,const std::string& name,unsigned slots,unsigned window,bool fault=false){
    auto a=read_bytes(root+"/"+name+"/act"),w=read_bytes(root+"/"+name+"/w"),gold=read_bytes(root+"/"+name+"/gold");
    const unsigned n=gold.size()/4, blocks=name=="down"?64:name=="attn_output"?32:20, mode=name=="upper",base=1536;
    need(n>16&&a.size()%16==0&&w.size()==n*blocks*(mode?18:34),"fixture dimensions");
    if(fault){w[0]=0;w[1]=0x7c;} // Numerical fault in a row whose score is otherwise irrelevant.
    a.insert(a.end(),w.begin(),w.end());const unsigned beats=a.size()/16;
    Vstream_top d;d.mode=mode;d.blocks=blocks;d.act_beats=(blocks*34+15)/16;d.rows=n;d.base_id=base;reset(d);
    uint32_t ptr=0,got=0,clk=0,at16=0,wait_beat=0,wait_dot=0,take_block=0,first_w=0;
    bool held=false;
    while(got<n && clk<1000000){
        bool slot=(uint64_t(clk+1)*slots/window)!=(uint64_t(clk)*slots/window);
        d.valid=ptr<beats && (slot||held);d.result_ready=1;d.beat_error=fault && ptr+1==beats;
        if(ptr<beats)std::memcpy(&d.data[0],a.data()+ptr*16,16);
        d.eval();
        if(ptr>=d.act_beats){wait_beat+=d.valid&&!d.ready;wait_dot+=d.block_valid&&!d.dot_ready;take_block+=d.block_valid&&d.dot_ready;}
        held=d.valid&&!d.ready;
        if(d.valid&&d.ready){if(ptr==d.act_beats)first_w=clk;ptr++;}
        if(d.result_valid){
            uint32_t expected;std::memcpy(&expected,gold.data()+4*got,4);
            need(d.id==base+got,"wrong row ID "+name);
            if(!fault||got>0)need(expected==d.result,"wrong row score "+name+" at "+std::to_string(got));
            ++got;if(got==16)at16=clk;
        }
        d.clk=1;d.eval();d.clk=0;d.eval();++clk;
    }
    need(got==n&&ptr==beats&&d.seen==n&&take_block==n*blocks,"stream incomplete "+name);
    need(bool(d.numeric_fault)==fault&&bool(d.transport_fault)==bool(fault&&mode),"fault mismatch "+name);
    std::cout<<"STREAM,"<<name<<","<<slots<<","<<window<<","<<fault<<","<<n<<","<<clk-1-at16<<","<<n-16
             <<","<<clk-first_w<<","<<ptr<<","<<wait_beat<<","<<wait_dot<<","<<take_block<<"\n";
}

static void raw(bool abort){
    Vstream_top d;d.mode=2;d.blocks=1;d.rows=64;d.base_id=0;reset(d);
    // Each group of eight products has the same signed integer. The exact native FP parity
    // recurrence and pair tree are computed independent of the RTL's block scheduling.
    std::vector<unsigned> lengths={1,1,3,2,21,5,64,1,20,2,19,1,1,64,20,1};
    std::vector<uint32_t> expected;float accum[2]={};unsigned row=0,g=0,got=0;
    bool held_input=false,held_output=false;uint32_t saved=0,clk=0;
    bool aborted=!abort;
    while((got<lengths.size()||!aborted)&&clk<20000){
        d.valid=row<lengths.size()&&(held_input||clk%7!=2);
        d.result_ready=(clk%103<26)&&(clk%5!=3);
        uint8_t wb[36]={},xb[36]={};
        const int q=static_cast<int>((row*57+g*31)%256)-128,x=static_cast<int>((g*37+85)%256)-128;
        const bool neg=(g+row)&1;
        wb[1]=neg?0xbc:0x3c;xb[1]=0x3c;std::memset(wb+2,uint8_t(q),32);std::memset(xb+2,uint8_t(x),32);
        std::memcpy(&d.raw_w[0],wb,36);std::memcpy(&d.raw_a[0],xb,36);
        d.raw_last=row<lengths.size() && g+1==lengths[row];
        d.eval();
        if(held_output)need(d.result_valid&&d.result==saved,"raw held output mutated");
        held_input=d.valid&&!d.ready;
        held_output=d.result_valid&&!d.result_ready;saved=d.result;
        if(d.valid&&d.ready){
            accum[g%2]+=float(8*q*x)*(neg?-1.0f:1.0f);
            if(d.raw_last){
                expected.push_back(bits((accum[0]*4)+(accum[1]*4)));
                ++row;g=0;accum[0]=accum[1]=0;
            }else ++g;
        }
        if(d.result_valid&&d.result_ready){
            need(got<expected.size()&&d.result==expected[got],"raw result/order "+std::to_string(got));++got;
        }
        d.clk=1;d.eval();d.clk=0;d.eval();++clk;
        if(!aborted && clk>=40 && held_output){
            reset(d);row=g=got=0;expected.clear();held_output=held_input=false;accum[0]=accum[1]=0;aborted=true;
        }
    }
    need(got==lengths.size() && aborted,"raw deadlock/reset coverage");
    std::cout<<"RAW,"<<abort<<","<<got<<","<<clk<<"\n";
}

int main(int argc,char**argv)try{
    need(argc==2,"fixture path");raw(false);raw(true);
    for(auto name:{"lm","upper","q","attn_output","gate","up","down"})
        for(auto rate:std::array<std::pair<unsigned,unsigned>,3>{{{1,1},{15,16},{15,32}}})
            stream(argv[1],name,rate.first,rate.second);
    stream(argv[1],"upper",15,16,true);
    std::cout<<"PASS\n";return 0;
}catch(const std::exception& e){std::cerr<<"FAIL "<<e.what()<<"\n";return 1;}
