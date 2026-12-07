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
    for(bool write:{false,true})for(bool cross:{false,true}){
        Port p;reset_pins();
        const uint32_t addr=cross ? rom+4080 : 0x7ffffff0;
        d.m_axi_arvalid=!write;d.m_axi_awvalid=write;d.m_axi_araddr[0]=d.m_axi_awaddr[0]=addr;
        d.m_axi_arlen=d.m_axi_awlen=cross?1:0;p.drive(d,memory,0,0,false);
        rejected([&](){p.update(d,memory,0,0);},cross?"Malformed":"Out-of-image");
    }
    for(auto s:{"0","-1","2x","4294967296"})
        rejected([&](){latency(s);}, *s=='-' || std::string(s)=="2x"?"positive integer":"out of range");
    rejected([&](){memory.read(ram+8192);},"unwritten");
    std::cout<<"PASS early W, stalled responses, burst cadence, latency parsing, read/write 4KiB and arena guards\n";
    return 0;
} catch(const std::exception &e) {std::cerr<<e.what()<<"\n";return 2;}
