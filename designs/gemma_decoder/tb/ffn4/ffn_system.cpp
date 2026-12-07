// Full-device GDE1 replay derived from the resident acceptance harness at 582e49b
// (mmio_replay.cpp). Added: a per-port ledger that attributes every accepted op17
// read beat to the gate, up or down matrix, a hard four-port striping gate, and a
// dump of each FFN command's actual DDR input and output bytes.
#include "axi_memory.hpp"

static bool bit(uint8_t value,unsigned port) {return (value>>port)&1;}
static unsigned field(uint32_t bus,unsigned width,unsigned port) {
    return (bus>>(width*port))&((1u<<width)-1);
}
static void put(CData &bus,unsigned width,unsigned port,unsigned value) {
    const unsigned shift=width*port;
    const unsigned mask=((1u<<width)-1)<<shift;
    bus=(bus&~mask)|(value<<shift);
}

class Port {
    std::deque<Burst> reads,writes;
    std::deque<WriteBeat> data;
    std::optional<ReadBeat> returning;
    unsigned pending_write_responses=0;
    bool send_response=false;
    std::optional<std::array<uint32_t,4>> ar_hold,aw_hold;
    std::optional<std::array<uint32_t,6>> w_hold;
    static void burst(DDR &mem,const std::array<uint32_t,4> &value) {
        const auto &[address,len,size,format]=value;
        const unsigned bytes=16*(len+1);
        if(size!=4 || format!=1 || address%16!=0 || (address&4095)+bytes>4096)
            throw std::runtime_error("Malformed 128-bit AXI burst, address "+std::to_string(address));
        mem.region(address,bytes);
    }
public:
    U64 r_bytes=0,w_bytes=0,ar=0,b=0;
    std::optional<uint32_t> accepted_read;
    bool idle() const {
        return reads.empty()&&writes.empty()&&data.empty()&&!returning&&!pending_write_responses&&!send_response;
    }
    void drive(Vobserved_decoder &dut,DDR &mem,unsigned lane,U64 cycle,bool stalls) {
        const auto enabled=[=](unsigned p,unsigned bias){return !stalls || (cycle+3*lane+bias)%p>1;};
        put(dut.m_axi_arready,1,lane,reads.size()<64&&enabled(5,0));
        put(dut.m_axi_awready,1,lane,writes.size()<64&&enabled(7,3));
        put(dut.m_axi_wready,1,lane,data.size()<512&&enabled(11,5));
        if(!returning&&!reads.empty()&&enabled(7,0)){
            const auto &current=reads.front();
            returning=ReadBeat{mem.read(current.address),current.remaining==1,0};
        }
        if(returning) std::memcpy(&dut.m_axi_rdata[4*lane],returning->bits.data(),16);
        put(dut.m_axi_rvalid,1,lane,returning.has_value());
        put(dut.m_axi_rlast,1,lane,returning&&returning->last);
        put(dut.m_axi_rresp,2,lane,returning?returning->response:0);
        if(!send_response && pending_write_responses && enabled(13,0)) send_response=true;
        put(dut.m_axi_bvalid,1,lane,send_response);
        put(dut.m_axi_bresp,2,lane,0);
    }
    void update(const Vobserved_decoder &dut,DDR &mem,unsigned lane) {
        const std::array<uint32_t,4> a={dut.m_axi_araddr[lane],field(dut.m_axi_arlen,8,lane),
            field(dut.m_axi_arsize,3,lane),field(dut.m_axi_arburst,2,lane)};
        const std::array<uint32_t,4> aw={dut.m_axi_awaddr[lane],field(dut.m_axi_awlen,8,lane),
            field(dut.m_axi_awsize,3,lane),field(dut.m_axi_awburst,2,lane)};
        std::array<uint32_t,6> w{};
        std::memcpy(w.data(),&dut.m_axi_wdata[4*lane],16);
        w[4]=uint32_t((dut.m_axi_wstrb>>(16*lane))&0xffff);
        w[5]=bit(dut.m_axi_wlast,lane);
        const bool av=bit(dut.m_axi_arvalid,lane),wv=bit(dut.m_axi_wvalid,lane),awv=bit(dut.m_axi_awvalid,lane);
        const bool ac=av&&bit(dut.m_axi_arready,lane),wc=wv&&bit(dut.m_axi_wready,lane),
                   awc=awv&&bit(dut.m_axi_awready,lane);
        require(!ar_hold || (av&&a==*ar_hold),"AR mutated under stall");
        require(!aw_hold || (awv&&aw==*aw_hold),"AW mutated under stall");
        require(!w_hold || (wv&&w==*w_hold),"W mutated under stall");
        ar_hold=av&&!ac?std::optional(a):std::nullopt;
        aw_hold=awv&&!awc?std::optional(aw):std::nullopt;
        w_hold=wv&&!wc?std::optional(w):std::nullopt;
        if(ac){burst(mem,a);reads.push_back({a[0],a[1]+1});++ar;}
        if(bit(dut.m_axi_rvalid,lane)&&bit(dut.m_axi_rready,lane)){
            require(returning&& !reads.empty(),"Unexpected R handshake");
            r_bytes+=16;
            returning.reset();
            auto &front=reads.front();
            accepted_read=front.address;
            if(--front.remaining==0) reads.pop_front();
            else front.address+=16;
        }
        if(awc){burst(mem,aw);writes.push_back({aw[0],aw[1]+1});}
        if(wc){
            WriteBeat payload{{},uint16_t(w[4]),bool(w[5])};
            std::memcpy(payload.bits.data(),w.data(),16);
            data.push_back(payload);
        }
        if(bit(dut.m_axi_bvalid,lane)&&bit(dut.m_axi_bready,lane)){
            require(send_response&&pending_write_responses,"Unexpected B handshake");
            ++b;--pending_write_responses;send_response=false;
        }
        if(!writes.empty()&&!data.empty()){
            auto &destination=writes.front();
            auto beat=data.front();data.pop_front();
            require(beat.last==(destination.remaining==1),"Wrong WLAST");
            mem.write(destination.address,beat.bits,beat.strobe);
            w_bytes+=__builtin_popcount(beat.strobe);
            if(--destination.remaining==0){writes.pop_front();++pending_write_responses;}
            else destination.address+=16;
        }
    }
};

using Counts=std::array<U64,4>;
using Lanes=std::array<Counts,4>;

class Campaign {
    Vobserved_decoder dut;
    DDR memory;
    std::array<Port,4> ports;
    std::map<std::pair<unsigned,unsigned>,Command> plan;
    std::map<std::pair<unsigned,unsigned>,Window> watched;
    std::vector<unsigned> prompt,expected;
    std::map<unsigned,std::array<U64,5>> engines;
    std::optional<Active> active;
    Lanes before{};
    U64 cycle=0,limit;
    std::optional<uint32_t> submitted_token;
    unsigned warmup_last=0,gather_last=0,retired=0,watches=0,ffn_commands=0;
    static constexpr uint32_t MATRIX=1392640;
    // ledger[stream][port]: gate, up, down, then activation and anything else.
    std::array<std::array<U64,4>,5> ledger{};
    bool require_striped;
    std::ofstream ffn_in,ffn_out;
    void attribute(unsigned lane,uint32_t a) {
        if(!active || active->op!=17) return;
        const uint32_t act=dut.cmd_src0,one=dut.cmd_src1,two=dut.cmd_src2;
        unsigned s=4;
        if(a>=act && a<act+688) s=3;
        else if(two) {
            // In-place layout: src1 is gate then up, src2 is down.
            if(a>=one && a<one+2*MATRIX) s=(a-one)/MATRIX;
            else if(a>=two && a<two+MATRIX) s=2;
        } else if(a>=one && a<one+3*MATRIX) s=(a-one)/MATRIX;   // historical fused arena
        ledger[s][lane]+=16;
    }
    void dump(std::ofstream &to,uint32_t address,unsigned bytes) {
        for(unsigned i=0;i<bytes;i+=16){const Beat b=memory.read(address+i);to.write(reinterpret_cast<const char*>(b.data()),16);}
        to.flush();
    }
    bool stalls,aw_ready=false,w_ready=false,ar_ready=false;
    Lanes counters() const {
        Lanes result{};
        for(unsigned i=0;i<4;++i) result[i]={ports[i].r_bytes,ports[i].w_bytes,ports[i].ar,ports[i].b};
        return result;
    }
    bool idle() const {return std::all_of(ports.begin(),ports.end(),[](const Port &p){return p.idle();});}
    std::string where() const {
        std::ostringstream out;
        out<<" cycle="<<cycle<<" position="<<unsigned(dut.cmd_position)<<" pc="<<unsigned(dut.cmd_index)
           <<" op="<<unsigned(dut.cmd_op)<<" src0=0x"<<std::hex<<dut.cmd_src0<<" src1=0x"<<dut.cmd_src1
           <<" src2=0x"<<dut.cmd_src2<<" dst=0x"<<dut.cmd_dst;
        return out.str();
    }
    void observe() {
        if(dut.observed_issue){
            require(!active&&idle(),"New command while a prior device operation remains");
            const Command event={dut.cmd_position,dut.cmd_index,dut.cmd_op,dut.cmd_layer,dut.cmd_head,dut.cmd_width,
                dut.cmd_rows,dut.cmd_src0,dut.cmd_src1,dut.cmd_src2,dut.cmd_dst,dut.cmd_read_bytes,dut.cmd_write_bytes,
                dut.cmd_first_key,dut.cmd_visible_keys};
            if(dut.cmd_index!=0)
                require(submitted_token && *submitted_token==dut.cmd_token_id,
                        "Issued descriptor token differs from submitted hardware feedback or prompt");
            const auto &want=plan.at({dut.cmd_position,dut.cmd_index});
            if(event!=want){
                for(unsigned i=0;i<event.size();++i)
                    if(event[i]!=want[i])std::cerr<<"descriptor field "<<i<<" actual "<<event[i]<<" expected "<<want[i]<<"\n";
                throw std::runtime_error("Command descriptor differs from frozen profile");
            }
            before=counters();
            active=Active{dut.cmd_op,dut.cmd_index,dut.cmd_position,dut.cmd_token_id,dut.cmd_epoch,0,0,0,0,cycle};
        }
        if(!dut.observed_retire) return;
        require(active && dut.observed_index==active->index && dut.observed_position==active->position &&
                dut.observed_epoch==active->epoch && dut.observed_quiescent && idle(),"Unexpected or nonquiescent retirement");
        require(!dut.observed_fault,"Hardware reports operator fault");
        require(dut.observed_read_bytes==dut.cmd_read_bytes&&dut.observed_write_bytes==dut.cmd_write_bytes,
                "Endpoint logical byte count differs");
        const Lanes now=counters();
        Counts total{};
        for(unsigned i=0;i<4;++i){
            Counts delta{};
            for(unsigned j=0;j<4;++j){delta[j]=now[i][j]-before[i][j]; total[j]+=delta[j];}
            if(delta!=Counts{}) std::cout<<"port,"<<active->position<<","<<active->index<<","<<i<<","<<delta[0]
                <<","<<delta[1]<<","<<delta[2]<<","<<delta[3]<<"\n";
        }
        require(dut.cmd_read_bytes<=total[0]&&bool(dut.cmd_read_bytes)==bool(total[0])&&dut.cmd_write_bytes==total[1],
                "Logical bytes lack physical AXI evidence");
        auto it=watched.find({active->token,active->index});
        if(it!=watched.end()){memory.check(it->second.address,it->second.bits);++watches;}
        const unsigned p=active->position,idx=active->index,op=active->op;
        if(idx==gather_last){
            require(dut.cmd_write_bytes==4 && p+1>=prompt.size() && p+1<prompt.size()+expected.size(),
                    "Unexpected gather store");
            auto &region=memory.region(dut.cmd_dst,4);
            const auto offset=dut.cmd_dst-region.base;
            require(!region.rom && std::all_of(region.born.begin()+offset,region.born.begin()+offset+4,
                    [](uint8_t written){return written!=0;}),"Gather result missing from DDR");
            unsigned id=0;
            for(unsigned i=0;i<4;++i) id|=uint32_t(region.ram[offset+i])<<(8*i);
            std::cout<<"retire,"<<p<<","<<idx<<","<<op<<","<<dut.cmd_read_bytes<<","<<dut.cmd_write_bytes<<","<<total[0]
                        <<","<<total[1]<<","<<total[2]<<","<<total[3]<<","<<cycle-active->start_cycle<<"\n";
            std::cout<<"ddr_token,"<<p<<","<<id<<std::endl;
            const auto want=expected.at(p+1-prompt.size());
            require(id==want,"Gather DDR token mismatch: observed "+std::to_string(id)+", expected "+std::to_string(want));
        } else {
            std::cout<<"retire,"<<p<<","<<idx<<","<<op<<","<<dut.cmd_read_bytes<<","<<dut.cmd_write_bytes<<","<<total[0]
                        <<","<<total[1]<<","<<total[2]<<","<<total[3]<<","<<cycle-active->start_cycle<<"\n";
        }
        if(op==17){
            std::cout<<"ffn,"<<p<<","<<idx<<","<<unsigned(dut.cmd_layer)<<","<<cycle-active->start_cycle;
            for(const auto &stream:ledger)for(U64 bytes:stream)std::cout<<","<<bytes;
            std::cout<<"\n";
            if(require_striped){
                require(dut.cmd_src2!=0,"op17 still addresses a fused weight arena");
                for(unsigned s=0;s<3;++s)for(unsigned lane=0;lane<4;++lane)
                    require(ledger[s][lane]==MATRIX/4,"op17 matrix "+std::to_string(s)+" is not striped on HP"+std::to_string(lane));
                require(ledger[3]==std::array<U64,4>{688,0,0,0}&&ledger[4]==std::array<U64,4>{},"op17 read outside its activation and matrices");
            }
            dump(ffn_in,dut.cmd_src0,688);dump(ffn_out,dut.cmd_dst,2560);
            ledger={};++ffn_commands;
        }
        ++retired;++engines[op][0];
        for(unsigned i=0;i<4;++i)engines[op][i+1]+=total[i];
        active.reset();
    }
    void tick() try {
        require(cycle<limit,"Verilator campaign cycle budget expired");
        dut.clk=0;
        for(unsigned i=0;i<4;++i)ports[i].drive(dut,memory,i,cycle,stalls);
        dut.eval();
        aw_ready=dut.s_axi_awready;w_ready=dut.s_axi_wready;ar_ready=dut.s_axi_arready;
        if(dut.resetn){
            observe();
            for(unsigned i=0;i<4;++i){
                ports[i].accepted_read.reset();ports[i].update(dut,memory,i);
                if(ports[i].accepted_read)attribute(i,*ports[i].accepted_read);
            }
        }
        dut.clk=1;dut.eval();++cycle;
    } catch(const std::exception &e) {throw std::runtime_error(e.what()+where());}
    void write(unsigned reg,unsigned value) {
        dut.s_axi_awaddr=reg;dut.s_axi_awvalid=1;
        dut.s_axi_wdata=value;dut.s_axi_wstrb=15;dut.s_axi_wvalid=1;
        while(dut.s_axi_awvalid||dut.s_axi_wvalid){
            tick();
            if(aw_ready)dut.s_axi_awvalid=0;
            if(w_ready)dut.s_axi_wvalid=0;
        }
        while(!dut.s_axi_bvalid)tick();
        require(dut.s_axi_bresp==0,"MMIO command write SLVERR at "+std::to_string(reg)+where());
        dut.s_axi_bready=1;tick();dut.s_axi_bready=0;
    }
    unsigned read(unsigned reg) {
        dut.s_axi_araddr=reg;dut.s_axi_arvalid=1;
        do tick();while(!ar_ready);
        dut.s_axi_arvalid=0;
        while(!dut.s_axi_rvalid)tick();
        require(dut.s_axi_rresp==0,"MMIO status read SLVERR at "+std::to_string(reg)+where());
        const unsigned value=dut.s_axi_rdata;
        dut.s_axi_rready=1;tick();dut.s_axi_rready=0;
        return value;
    }
    unsigned result(bool begin,bool gather) {
        for(;;){
            const unsigned status=read(8);
            if(status&2){
                require(status==(2u|(begin?16u:0)|(gather?8u:0))&&read(0x7c)==3&&idle()&&!active,
                        "Unexpected terminal MMIO status "+std::to_string(status)+where());
                break;
            }
            // MMIO polls are throttled to avoid spending more host time on observations than RTL.
            for(unsigned i=0;i<1024;++i)tick();
        }
        require(read(0x44)==retired&&read(0x48)==retired&&read(0x4c)==0,
                "MMIO issue, retirement or stale count differs from actual handshakes");
        return gather?read(0x40):0;
    }
    unsigned token(unsigned p,unsigned id,bool gather) {
        submitted_token=id;
        if(expected.size()!=2) std::cout<<"submit,"<<p<<","<<id<<","<<gather<<std::endl;
        write(0x10,id);write(0x14,p);write(0x18,gather);write(4,2);
        return result(false,gather);
    }
public:
    Campaign(const std::string &path,bool stop,U64 cycles,bool striped,const std::string &out):
        memory(path+"/arenas.tsv"),limit(cycles),stalls(stop),require_striped(striped),
        ffn_in(out+"/ffn-in.bin",std::ios::binary),ffn_out(out+"/ffn-out.bin",std::ios::binary) {
        require(bool(ffn_in)&&bool(ffn_out),"Unable to create FFN byte dumps");
        std::ifstream deck(path+"/expected.tsv");
        for(;;){
            Command c{};
            if(!(deck>>c[0]))break;
            for(unsigned i=1;i<c.size();++i)require(bool(deck>>c[i]),"Truncated frozen command");
            require(plan.emplace(std::pair{c[0],c[1]},c).second,"Duplicate frozen command");
        }
        std::ifstream watch(path+"/watched.tsv");
        unsigned tok,idx,addr;
        std::string s;
        while(watch>>tok>>idx>>addr>>s){
            std::ifstream in(path+"/"+s,std::ios::binary);
            std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(in)),{});
            require(bytes.size()==(idx==5?4096:idx==4?688:2560),"Bad watched byte extent");
            require(watched.emplace(std::pair{tok,idx},Window{addr,std::move(bytes)}).second,"Duplicate watch");
        }
        std::ifstream request(path+"/request.tsv");
        for(auto *dest:{&prompt,&expected}){
            std::getline(request,s);
            std::istringstream line(s);
            unsigned n;
            while(line>>n)dest->push_back(n);
        }
        require(bool(request>>warmup_last>>gather_last)&&warmup_last==542&&gather_last==545&&
                !prompt.empty()&&(expected.size()==2||expected.size()==16)&&prompt.size()+expected.size()-1<=2048,"Wrong full-device profile");
    }
    void run() {
        dut.s_axi_awprot=dut.s_axi_arprot=dut.s_axi_awvalid=dut.s_axi_wvalid=dut.s_axi_arvalid=0;
        dut.s_axi_bready=dut.s_axi_rready=dut.resetn=0;
        for(unsigned i=0;i<4;++i)tick();
        dut.resetn=1;
        require(read(0)==0x47444501&&read(0x58)==2048&&read(0x68)==0x01080007&&
                read(0x6c)==warmup_last&&read(0x70)==gather_last&&read(0x74)==0x35ffe&&read(0x78)==0,
                "Full-device MMIO ABI, contract or absence of fallback differs");
        write(12,9);
        for(unsigned i=0;i<7;++i)write(0x20+4*i,memory.base(i));
        write(4,1);result(true,false);
        unsigned output=0;
        for(unsigned i=0;i<prompt.size();++i)output=token(i,prompt[i],i+1==prompt.size());
        for(unsigned step=0;step<expected.size();++step){
            // Each decode submission consumes the preceding MMIO result register read.
            if(step) output=token(prompt.size()+step-1,output,true);
            std::cout<<"token,"<<step<<","<<output<<std::endl;
            require(output==expected[step],"MMIO token mismatch at output "+std::to_string(step)+
                    ": observed "+std::to_string(output)+", expected "+std::to_string(expected[step]));
        }
        require(retired==1+(prompt.size()-1)*warmup_last+expected.size()*gather_last,"Missing actual retirement");
        require(ffn_commands==18*(prompt.size()+expected.size()-1),"Missing native FFN command");
        std::cout<<"summary,"<<retired<<","<<watches<<","<<cycle<<"\n";
        for(const auto &[op,v]:engines)
            std::cout<<"engine,"<<op<<","<<v[0]<<","<<v[1]<<","<<v[2]<<","<<v[3]<<","<<v[4]<<"\n";
    }
};

int main(int argc,char **argv) try {
    require(argc==6,"usage ffn_system FIXTURE_DIR normal|stalls CYCLE_LIMIT fused|striped OUTPUT_DIR");
    const std::string routing=argv[4];
    require(routing=="fused"||routing=="striped","Unexpected FFN routing expectation");
    const std::string mode=argv[2];
    require(mode=="normal"||mode=="stalls","Unexpected mode");

    Campaign app(argv[1],mode=="stalls",std::stoull(argv[3]),routing=="striped",argv[5]);
    app.run();
    return 0;
} catch(const std::exception &e) {
    std::cerr<<e.what()<<"\n";
    return 2;
}
