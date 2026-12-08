#define DDR_PORT_TEST
#include "ffn_system.cpp"

// Exercise the exact responder used in the system replay. Drive pin handshakes
// directly, without evaluating a clock on the decoder or using decoder timing.
int main(int argc,char **argv) try {
    require(argc==2,"usage ddr_port_test ARENAS");
    DDR memory(argv[1]);
    Vobserved_decoder d;
    const uint32_t rom=memory.base(0),ram=memory.base(3);
    auto reset_pins=[&](){
        d.m_axi_arvalid=d.m_axi_awvalid=d.m_axi_wvalid=0;
        d.m_axi_rready=d.m_axi_bready=1;
        d.m_axi_arburst=d.m_axi_awburst=1; d.m_axi_arsize=d.m_axi_awsize=4;
        d.m_axi_arlen=d.m_axi_awlen=0;d.m_axi_wlast=1;d.m_axi_wstrb=0xffff;
    };
    auto rejected=[&](auto f,const char *message){
        try{f();}catch(const std::exception &e){require(std::string(e.what()).find(message)!=std::string::npos,"Wrong failure");return;}
        throw std::runtime_error(std::string("Missing rejection: ")+message);
    };
    for(auto [rl,wl] : {std::pair{1u,1u},std::pair{24u,12u}}){
        Port p;p.timing(rl,wl);reset_pins();
        for(unsigned t=0;t<96;++t){
            d.m_axi_arvalid=d.m_axi_awvalid=d.m_axi_wvalid=t<64;
            d.m_axi_araddr[0]=rom+16*t;d.m_axi_awaddr[0]=ram+16*t;
            p.drive(d,memory,0,t,false);
            require(bool(d.m_axi_rvalid&1)==(t>=rl&&t<64+rl),"First R pipeline spacing/latency");
            require(bool(d.m_axi_bvalid&1)==(t>=wl&&t<64+wl),"B pipeline spacing/latency");
            if(d.m_axi_rvalid&1){
                auto want=memory.read(rom+16*(t-rl));
                require(!std::memcmp(want.data(),&d.m_axi_rdata[0],16),"Out-of-order R");
            }
            p.update(d,memory,0,t);
        }
        require(p.idle() && p.stats.r==64 && p.stats.b==64 && p.stats.w==64,"Outstanding leak");
        require(p.stats.rpeak==rl && p.stats.wpeak==wl,"Outstanding depth");
        std::cout<<"pipeline,"<<rl<<","<<wl<<",64,"<<p.stats.rpeak<<","<<p.stats.wpeak<<"\n";
    }
    {
        Port p;p.timing(24,12);reset_pins();
        // Four W beats precede their AW. The returned B depends on the AW edge,
        // regardless of the host bookkeeping needed to match the buffered beats.
        for(unsigned t=0;t<45;++t){
            d.m_axi_arvalid=t==0; d.m_axi_araddr[0]=rom; d.m_axi_arlen=3;
            d.m_axi_awvalid=t==8; d.m_axi_awaddr[0]=ram; d.m_axi_awlen=3;
            d.m_axi_wvalid=t<4; d.m_axi_wlast=t==3; d.m_axi_wdata[0]=t;
            d.m_axi_rready=t>=28; d.m_axi_bready=t>=24;
            p.drive(d,memory,0,t,false);
            require(bool(d.m_axi_rvalid&1)==(t>=24&&t<32),"Held RVALID");
            require(bool(d.m_axi_bvalid&1)==(t>=20&&t<=24),"Held BVALID");
            if(t>=24&&t<=28) {
                auto want=memory.read(rom);
                require(!std::memcmp(want.data(),&d.m_axi_rdata[0],16) && !(d.m_axi_rlast&1),"R changed under stall");
            }
            p.update(d,memory,0,t);
        }
        require(p.idle() && p.stats.first.min==28 && p.stats.reply.min==16 &&
                p.stats.gap.count==3 && p.stats.gap.sum==0 &&
                p.stats.stalled[1]==4 && p.stats.stalled[4]==4,"Backpressure stats");
    }
    {
        // Independent queue scoreboard with seeded R/B backpressure and the
        // existing deterministic five-channel stall schedule. Sources hold
        // VALID/payload until each independent handshake.
        Port p;p.timing(24,12);reset_pins();
        unsigned next_ar=0,next_aw=0,next_w=0,next_r=0,next_b=0;
        std::array<U64,128> ars{},aws{},wlast{};
        uint32_t seed=0xa5319u;
        for(unsigned t=0;t<2000;++t){
            seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;
            d.m_axi_arvalid=next_ar<128;d.m_axi_awvalid=next_aw<128;d.m_axi_wvalid=next_w<128;
            d.m_axi_araddr[0]=rom+16*next_ar;d.m_axi_awaddr[0]=ram+16*next_aw;
            d.m_axi_rready=seed&1;d.m_axi_bready=(seed>>1)&1;
            d.m_axi_wdata[0]=next_w;d.m_axi_wstrb=0x000f;
            p.drive(d,memory,0,t,true);
            if(d.m_axi_arvalid && (d.m_axi_arready&1))ars[next_ar++]=t;
            if(d.m_axi_awvalid && (d.m_axi_awready&1))aws[next_aw++]=t;
            if(d.m_axi_wvalid && (d.m_axi_wready&1))wlast[next_w++]=t;
            if(d.m_axi_rready && (d.m_axi_rvalid&1)){
                require(next_r<next_ar && t-ars[next_r]>=24,"Premature random R");
                auto expected=memory.read(rom+16*next_r++);
                require(!std::memcmp(expected.data(),&d.m_axi_rdata[0],16),"Random R mismatch");
            }
            if(d.m_axi_bready && (d.m_axi_bvalid&1)){
                require(next_b<next_aw && next_b<next_w && t-std::max(aws[next_b],wlast[next_b])>=12,
                        "Premature random B");
                ++next_b;
            }
            p.update(d,memory,0,t);
            if(next_r==128 && next_b==128)break;
        }
        require(next_r==128 && next_b==128 && p.idle() && p.stats.wbytes==512,"Random coverage");
        require(std::all_of(p.stats.stalled.begin(),p.stats.stalled.end(),[](U64 n){return n>0;}),"No channel stalls");
        for(unsigned i=0;i<128;++i)memory.check(ram+16*i,{uint8_t(i),0,0,0});
        std::cout<<"seed,0xa5319,128,512,all five channels stalled\n";
    }
    for(bool write:{false,true})for(bool cross:{false,true}){
        Port p;reset_pins();
        const uint32_t addr=cross ? rom+4080 : 0x7ffffff0;
        d.m_axi_arvalid=!write;d.m_axi_awvalid=write;d.m_axi_araddr[0]=d.m_axi_awaddr[0]=addr;
        d.m_axi_arlen=d.m_axi_awlen=cross?1:0;p.drive(d,memory,0,0,false);
        rejected([&](){p.update(d,memory,0,0);},cross?"Malformed":"Out-of-image");
    }
    {
        Port p;reset_pins();
        const uint32_t line=ram+8192,demand=line+16*7;
        Beat expected{};expected[0]=0xf1;
        memory.write(demand,expected,0xffff);
        d.m_axi_araddr[0]=line;d.m_axi_arlen=15;
        for(unsigned t=0;t<=16;++t){
            d.m_axi_arvalid=t==0;
            p.drive(d,memory,0,t,false);
            if(t>0) {
                require((d.m_axi_rvalid&1) && bool(d.m_axi_rlast&1)==(t==16),"Speculative fill cadence");
                if(t==8)require(!std::memcmp(expected.data(),&d.m_axi_rdata[0],16),"Wrong demand beat");
            }
            p.update(d,memory,0,t,demand);
        }
        require(p.idle() && p.stats.r==16 && p.stats.ar==1,"Incomplete speculative burst");
        rejected([&](){memory.read(line);},"unwritten");
        rejected([&](){memory.read(line+240);},"unwritten");
        reset_pins();d.m_axi_arvalid=1;d.m_axi_araddr[0]=line;d.m_axi_arlen=15;
        p.drive(d,memory,0,20,false);
        rejected([&](){p.update(d,memory,0,20,demand+256);},"cover its demand");
    }
    for(auto s:{"0","-1","2x","4294967296"})
        rejected([&](){latency(s);}, *s=='-' || std::string(s)=="2x"?"positive integer":"out of range");
    rejected([&](){memory.read(ram+8192);},"unwritten");
    std::cout<<"PASS early W, stalled responses, burst cadence, latency parsing, read/write 4KiB and arena guards\n";
    return 0;
} catch(const std::exception &e) {std::cerr<<e.what()<<"\n";return 2;}
