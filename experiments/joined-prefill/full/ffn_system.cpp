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

struct TimedBurst {
    uint32_t address;
    unsigned remaining;
    U64 accepted;
    bool first=true;
    U64 previous=0;
    std::optional<uint32_t> fill_demand;
};
struct Latencies {
    U64 count=0,sum=0,min=UINT64_MAX,max=0;
    void add(U64 n) { ++count; sum+=n; min=std::min(min,n); max=std::max(max,n); }
    void write(std::ostream &out) const {
        out<<","<<sum<<","<<(count?min:0)<<","<<max;
    }
};
struct Stats {
    U64 ar=0,r=0,aw=0,w=0,b=0,wbytes=0,rpeak=0,wpeak=0;
    std::array<U64,5> stalled{};
    Latencies first,reply,gap;
    void write(std::ostream &out) const {
        out<<","<<ar<<","<<r<<","<<aw<<","<<w<<","<<b<<","<<wbytes<<","<<rpeak<<","<<wpeak;
        for(auto n:stalled) out<<","<<n;
        first.write(out);reply.write(out);gap.write(out);
    }
};
class Port {
    std::deque<TimedBurst> reads,writes;
    std::deque<WriteBeat> data;
    std::optional<ReadBeat> returning;
    std::deque<U64> responses;
    unsigned read_latency=1,write_latency=1;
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
    Stats stats;
    void timing(unsigned r,unsigned w) { read_latency=r;write_latency=w; }
    U64 r_bytes=0,w_bytes=0,ar=0,b=0;
    std::optional<uint32_t> accepted_read;
    bool idle() const {
        return reads.empty()&&writes.empty()&&data.empty()&&!returning&&responses.empty()&&!send_response;
    }
    void drive(Vobserved_decoder &dut,DDR &mem,unsigned lane,U64 cycle,bool stalls) {
        const auto enabled=[=](unsigned p,unsigned bias){return !stalls || (cycle+3*lane+bias)%p>1;};
        put(dut.m_axi_arready,1,lane,reads.size()<64&&enabled(5,0));
        put(dut.m_axi_awready,1,lane,writes.size()<64&&enabled(7,3));
        put(dut.m_axi_wready,1,lane,data.size()<512&&enabled(11,5));
        if(!returning&&!reads.empty()&&cycle-reads.front().accepted>=read_latency&&enabled(7,0)){
            const auto &current=reads.front();
            returning=ReadBeat{mem.read(current.address,current.fill_demand && *current.fill_demand!=current.address),current.remaining==1,0};
        }
        if(returning) std::memcpy(&dut.m_axi_rdata[4*lane],returning->bits.data(),16);
        put(dut.m_axi_rvalid,1,lane,returning.has_value());
        put(dut.m_axi_rlast,1,lane,returning&&returning->last);
        put(dut.m_axi_rresp,2,lane,returning?returning->response:0);
        if(!send_response && !responses.empty() && cycle-responses.front()>=write_latency && enabled(13,0)) send_response=true;
        put(dut.m_axi_bvalid,1,lane,send_response);
        put(dut.m_axi_bresp,2,lane,0);
    }
    void update(const Vobserved_decoder &dut,DDR &mem,unsigned lane,U64 cycle,std::optional<uint32_t> fill_demand={}) {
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
        const bool rv=bit(dut.m_axi_rvalid,lane),bv=bit(dut.m_axi_bvalid,lane);
        const bool rc=rv&&bit(dut.m_axi_rready,lane),bc=bv&&bit(dut.m_axi_bready,lane);
        stats.stalled[0]+=av&&!ac;stats.stalled[1]+=rv&&!rc;
        stats.stalled[2]+=awv&&!awc;stats.stalled[3]+=wv&&!wc;stats.stalled[4]+=bv&&!bc;
        if(ac){
            burst(mem,a);
            reads.push_back({a[0],a[1]+1,cycle});
            if(fill_demand && a[1]==15) {
                require(a[0]==(*fill_demand & ~255u),"Local fill fails to cover its demand");
                reads.back().fill_demand=fill_demand;
            } else if(fill_demand) {
                require(a[1]==0 && a[0]==*fill_demand,"Local single read differs from demand");
            }
            ++ar;++stats.ar;
        }
        if(rc){
            ++stats.r;
            require(returning&& !reads.empty(),"Unexpected R handshake");
            r_bytes+=16;
            returning.reset();
            auto &front=reads.front();
            if(front.first){stats.first.add(cycle-front.accepted);front.first=false;}
            else stats.gap.add(cycle-front.previous-1);
            front.previous=cycle;
            accepted_read=front.address;
            if(--front.remaining==0) reads.pop_front();
            else front.address+=16;
        }
        if(awc){burst(mem,aw);writes.push_back({aw[0],aw[1]+1,cycle});++stats.aw;}
        if(wc){
            WriteBeat payload{{},uint16_t(w[4]),bool(w[5])};
            std::memcpy(payload.bits.data(),w.data(),16);
            data.push_back(payload);++stats.w;stats.wbytes+=__builtin_popcount(payload.strobe);
        }
        if(bc){
            require(send_response&&!responses.empty(),"Unexpected B handshake");
            ++b;++stats.b;stats.reply.add(cycle-responses.front());responses.pop_front();send_response=false;
        }
        while(!writes.empty()&&!data.empty()){
            auto &destination=writes.front();
            auto beat=data.front();data.pop_front();
            require(beat.last==(destination.remaining==1),"Wrong WLAST");
            mem.write(destination.address,beat.bits,beat.strobe);
            w_bytes+=__builtin_popcount(beat.strobe);
            if(--destination.remaining==0){writes.pop_front();responses.push_back(cycle);}
            else destination.address+=16;
        }
        stats.rpeak=std::max<U64>(stats.rpeak,reads.size());
        stats.wpeak=std::max<U64>(stats.wpeak,writes.size()+responses.size());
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
    unsigned warmup_last=0,gather_last=0,retired=0,watches=0,ffn_commands=0;
    static constexpr uint32_t MATRIX=1392640;
    // ledger[stream][port]: gate, up, down, then activation and anything else.
    std::array<std::array<U64,4>,5> ledger{};
    bool require_striped;
    bool joined=false,in_pair=false;
    static constexpr unsigned STRIDE=0x16000;
    std::map<uint32_t,Beat> shadow;
    std::array<std::map<uint32_t,Beat>,2> expected_public;
    std::ofstream samples;
    unsigned published=0,physical_groups=0;
    unsigned copy_w[2]{},copy_b[2]{};
    bool in_kv(uint32_t a)const{return a>=memory.base(4) && a<memory.base(4)+108527616;}
    void publish(unsigned position){
        require(copy_w[position]==1152 && copy_b[position]==1152 && expected_public[position].size()==1152,"copy write/B cardinality");
        for(auto& entry:expected_public[position])require(memory.read(entry.first)==entry.second,"published KV bytes differ");
        std::cout<<"publication,"<<position<<","<<copy_w[position]<<","<<copy_b[position]<<","<<cycle<<"\n";
    }
    void sample(unsigned pos,unsigned pc,unsigned op,unsigned address,unsigned length){
        const uint32_t header[]={pos,pc,op,length};
        samples.write(reinterpret_cast<const char*>(header),sizeof(header));
        for(unsigned i=0;i<length;i+=16){
            auto& reg=memory.region(address+i,std::min(16u,length-i));unsigned off=address+i-reg.base;
            for(unsigned j=0;j<std::min(16u,length-i);j++)require(reg.born[off+j],"unwritten sampled output");
            samples.write(reinterpret_cast<const char*>(&reg.ram[off]),std::min(16u,length-i));
        }
    }
    std::ofstream ffn_in,ffn_out,stats_out,local_out;
    bool trace_local=false;
    struct LocalRequest { bool write; uint32_t address; Beat data; };
    std::optional<LocalRequest> local;
    U64 local_reads=0,local_writes=0;
    std::ofstream logical_out;
    void local_bus() {
        if(dut.local_response){
            require(local.has_value() && !dut.local_error,"Unexpected local response or error");
            if(local->write && in_pair && active && active->op==10 && in_kv(local->address)){
                shadow[local->address]=local->data;expected_public[active->position][local->address]=local->data;
            } else if(local->write) require(memory.read(local->address)==local->data,"Local write data mismatch");
            else require(std::memcmp(local->data.data(),&dut.local_rdata[0],16)==0,"Local read data differs from demanded DDR beat");
            local.reset();
        }
        if(dut.local_request){
            require(!local && active && dut.local_route,"Overlapping or unowned local demand");
            const uint32_t a=dut.local_address;
            require((a&15)==0,"Unaligned demand");
            local=LocalRequest{bool(dut.local_write),a,{}};
            if(local->write){++local_writes;std::memcpy(local->data.data(),&dut.local_wdata[0],16);}
            else {++local_reads;local->data=(in_pair && active->op==11 && shadow.count(a)) ? shadow.at(a) : memory.read(a);}
            if(trace_local)local_event(local->write?'w':'r',a,1);
        }
    }
    void local_event(char kind,uint32_t address=0,unsigned len=0) {
        local_out<<active->index<<","<<active->op<<","<<kind<<","<<address<<","<<len<<"\n";
    }
    void attribute(unsigned lane,uint32_t a) {
        if(!active || active->op!=17) return;
        const uint32_t act=dut.cmd_src0,one=dut.cmd_src1,two=dut.cmd_src2;
        unsigned s=4;
        if((a>=act && a<act+688) || (dut.cmd_shared && a>=dut.cmd_second_src0 && a<dut.cmd_second_src0+688)) s=3;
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
            auto want=plan.at({dut.cmd_position,dut.cmd_index});
            if(in_pair && dut.cmd_position==1)for(unsigned i=7;i<=10;i++)
                if(want[i]>=memory.base(3) && want[i]<memory.base(3)+STRIDE) want[i]+=STRIDE;
            if(dut.cmd_shared)require(dut.cmd_epoch==9 && dut.cmd_position==0 && dut.cmd_second_src0==want[7]+STRIDE &&
                dut.cmd_second_dst==want[10]+STRIDE,"second resolved descriptor");
            physical_groups++;
            if(event!=want){
                for(unsigned i=0;i<event.size();++i)
                    if(event[i]!=want[i])std::cerr<<"descriptor field "<<i<<" actual "<<event[i]<<" expected "<<want[i]<<"\n";
                throw std::runtime_error("Command descriptor differs from frozen profile");
            }
            before=counters();
            active=Active{dut.cmd_op,dut.cmd_index,dut.cmd_position,dut.cmd_token_id,dut.cmd_epoch,0,0,0,0,cycle};
        }
        if(dut.observed_issue) {
            for(auto &p:ports)p.stats={};
            local_reads=local_writes=0;
            trace_local=active->position==6 && dut.local_route;
        }
        if(!dut.observed_retire) return;
        require(!local,"Retired with outstanding local operation");
        if(trace_local)local_event('T');
        trace_local=false;
        require(active && dut.observed_index==active->index && dut.observed_position==active->position &&
                dut.observed_epoch==active->epoch && dut.observed_quiescent && idle(),"Unexpected or nonquiescent retirement");
        require(!dut.observed_fault,"Hardware reports operator fault");
        require(dut.observed_read_bytes==dut.cmd_read_bytes&&dut.observed_write_bytes==dut.cmd_write_bytes,
                "Endpoint logical byte count differs");
        const Lanes now=counters();
        Counts total{};
        for(unsigned i=0;i<4;++i){
            const auto &s=ports[i].stats;
            stats_out<<active->position<<","<<active->index<<","<<active->op<<","<<i;
            s.write(stats_out);stats_out<<"\n";
            Counts delta{};
            for(unsigned j=0;j<4;++j){delta[j]=now[i][j]-before[i][j]; total[j]+=delta[j];}
            require(delta==Counts{s.r*16,s.wbytes,s.ar,s.b} && s.aw==s.b,"AXI handshake totals disagree");
            if(delta!=Counts{}) std::cout<<"port,"<<active->position<<","<<active->index<<","<<i<<","<<delta[0]
                <<","<<delta[1]<<","<<delta[2]<<","<<delta[3]<<"\n";
        }
        const bool reads_ok=dut.local_route ? dut.cmd_read_bytes==16*local_reads :
            dut.cmd_read_bytes<=total[0] && bool(dut.cmd_read_bytes)==bool(total[0]);
        if(dut.local_route){
            require(dut.cmd_write_bytes==16*local_writes,"Local demand write count differs");
            logical_out<<active->position<<","<<active->index<<","<<active->op<<","<<local_reads<<","<<local_writes
                       <<","<<total[0]/16<<","<<total[2]<<"\n";
        }
        const unsigned physical_writes=(in_pair && active->op==10) ? 0 : dut.cmd_write_bytes*(dut.cmd_shared?2:1);
        require(reads_ok && physical_writes==total[1],
                "Logical bytes lack physical AXI evidence");
        auto it=watched.find({active->token,active->index});
        if(it!=watched.end()){memory.check(it->second.address+(in_pair && active->position==1?STRIDE:0),it->second.bits);++watches;}
        const unsigned p=active->position,idx=active->index,op=active->op;
        if(dut.cmd_shared){
            auto other=watched.find({prompt[1],idx});
            if(other!=watched.end()){memory.check(other->second.address+STRIDE,other->second.bits);++watches;}
        }
        if(op==10){
            unsigned l=dut.cmd_layer;
            uint32_t addr=memory.base(4)+1024*(l/6*35328+l%6*512+(l%6==5 ? p : p%512));
            if(in_pair){
                uint32_t h[]={p,idx,op,1024};samples.write(reinterpret_cast<const char*>(h),sizeof(h));
                for(unsigned byte=0;byte<1024;byte+=16){
                    auto &v=expected_public[p].at(addr+byte);samples.write(reinterpret_cast<const char*>(v.data()),16);
                }
            } else sample(p,idx,op,addr,1024);
        }
        if(op!=1 && op!=10){
            sample(p,idx,op,dut.cmd_dst,dut.cmd_write_bytes);
            if(dut.cmd_shared) sample(p+1,idx,op,dut.cmd_second_dst,dut.cmd_write_bytes);
        }
        if(idx==gather_last){
            require(dut.cmd_write_bytes==4&&p+1>=prompt.size()&&p<prompt.size()+1,"Unexpected gather store");
            const unsigned id=expected.at(p+1-prompt.size());
            const std::vector<uint8_t> packed={uint8_t(id),uint8_t(id>>8),uint8_t(id>>16),uint8_t(id>>24)};
            memory.check(dut.cmd_dst,packed);
            std::cout<<"retire,"<<p<<","<<idx<<","<<op<<","<<dut.cmd_read_bytes<<","<<dut.cmd_write_bytes<<","<<total[0]
                        <<","<<total[1]<<","<<total[2]<<","<<total[3]<<","<<cycle-active->start_cycle<<"\n";
            std::cout<<"ddr_token,"<<p<<","<<id<<"\n";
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
                require(ledger[3]==std::array<U64,4>{dut.cmd_shared ? 1376u : 688u,0,0,0}&&ledger[4]==std::array<U64,4>{},"op17 read outside its activation and matrices");
            }
            dump(ffn_in,dut.cmd_src0,688);dump(ffn_out,dut.cmd_dst,2560);
            if(dut.cmd_shared){dump(ffn_in,dut.cmd_second_src0,688);dump(ffn_out,dut.cmd_second_dst,2560);}
            ledger={};ffn_commands+=dut.cmd_shared?2:1;
        }
        retired+=dut.cmd_shared?2:1;++engines[op][0];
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
            if(dut.first_published){require(in_pair && published==0,"publication order");publish(0);published++;}
            if(dut.kv_commit){
                auto slot=published;
                if((dut.m_axi_wvalid & dut.m_axi_wready)&1)copy_w[slot]++;
                if((dut.m_axi_bvalid & dut.m_axi_bready)&1)copy_b[slot]++;
            }
            observe();
            local_bus();
            if(trace_local){
                if((dut.m_axi_arvalid&dut.m_axi_arready)&1) local_event('R',dut.m_axi_araddr[0],field(dut.m_axi_arlen,8,0)+1);
                if((dut.m_axi_awvalid&dut.m_axi_awready)&1) local_event('W',dut.m_axi_awaddr[0],field(dut.m_axi_awlen,8,0)+1);
            }
            for(unsigned i=0;i<4;++i){
                ports[i].accepted_read.reset();
                std::optional<uint32_t> demand;
                if(i==0 && dut.local_route && (dut.m_axi_arvalid&dut.m_axi_arready&1)){
                    require(local && !local->write,"Local physical read without outstanding demand");
                    demand=local->address;
                }
                ports[i].update(dut,memory,i,cycle,demand);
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
        write(0x10,id);write(0x14,p);write(0x18,gather);write(4,2);
        return result(false,gather);
    }
public:
    Campaign(const std::string &path,bool stop,U64 cycles,bool striped,const std::string &out,unsigned rl,unsigned wl):
        memory(path+"/arenas.tsv"),limit(cycles),stalls(stop),require_striped(striped),
        ffn_in(out+"/ffn-in.bin",std::ios::binary),ffn_out(out+"/ffn-out.bin",std::ios::binary),
        stats_out(out+"/axi.csv"),local_out(out+"/decode-local.csv"),logical_out(out+"/logical.csv") {
        samples.open(out+"/cuts.bin",std::ios::binary);
        require(bool(samples),"numerical samples file");
        require(bool(stats_out)&&bool(local_out)&&bool(logical_out),"Unable to open timing sidecars");
        for(auto &p:ports)p.timing(rl,wl);
        stats_out<<"position,pc,op,hp,ar,r,aw,w,b,wbytes,rpeak,wpeak,arstall,rstall,awstall,wstall,bstall,"
                  "first_sum,first_min,first_max,b_sum,b_min,b_max,intraburst_idle_sum,intraburst_idle_min,intraburst_idle_max\n";
        local_out<<"pc,op,event,address,beats\n";
        logical_out<<"position,pc,op,demand_read_beats,demand_write_beats,physical_read_beats,ar\n";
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
                prompt.size()==6&&expected.size()==2,"Wrong full-device profile");
    }
    void run(bool paired) {
        joined=paired;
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
        if(joined){
            in_pair=true;write(0x10,prompt[0]);write(0x80,prompt[1]);write(0x84,memory.base(3)+STRIDE);
            write(0x14,0);write(0x18,0);write(4,3);result(false,false);
            require(read(0x88)==3 && published==1,"paired MMIO committed prefix");publish(1);published++;in_pair=false;
        }
        for(unsigned i=joined?2:0;i<prompt.size();++i)output=token(i,prompt[i],i+1==prompt.size());
        require(output==expected[0],"First prefill MMIO token differs from A53");
        std::cout<<"token,0,"<<output<<"\n";
        output=token(prompt.size(),output,true);
        require(output==expected[1],"Next decode MMIO token differs from A53");
        std::cout<<"token,1,"<<output<<"\n";
        require(retired==1+(prompt.size()-1)*warmup_last+2*gather_last,"Missing actual retirement");
        require(physical_groups==retired-(joined?90:0),"physical dispatch count");
        require(ffn_commands==18*(prompt.size()+1),"Missing native FFN command");
        std::cout<<"summary,"<<retired<<","<<watches<<","<<cycle<<"\n";
        for(const auto &[op,v]:engines)
            std::cout<<"engine,"<<op<<","<<v[0]<<","<<v[1]<<","<<v[2]<<","<<v[3]<<","<<v[4]<<"\n";
    }
};

static unsigned latency(const std::string &s) {
    require(!s.empty() && s.find_first_not_of("0123456789")==std::string::npos,"Expected positive integer latency");
    const auto n=std::stoull(s);
    require(n>=1 && n<=UINT32_MAX,"Latency out of range");return static_cast<unsigned>(n);
}

#ifndef DDR_PORT_TEST
int main(int argc,char **argv) try {
    require(argc==9,"usage ffn_system FIXTURE_DIR normal|stalls CYCLE_LIMIT fused|striped OUTPUT_DIR [READ_LATENCY WRITE_LATENCY]");
    const std::string routing=argv[4];
    require(routing=="fused"||routing=="striped","Unexpected FFN routing expectation");
    const std::string mode=argv[2];
    require(mode=="normal"||mode=="stalls","Unexpected mode");
    std::cout<<std::unitbuf;
    Campaign app(argv[1],mode=="stalls",std::stoull(argv[3]),routing=="striped",argv[5],latency(argv[6]),latency(argv[7]));
    require(std::string(argv[8])=="pair" || std::string(argv[8])=="scalar","profile");
    app.run(std::string(argv[8])=="pair");
    return 0;
} catch(const std::exception &e) {
    std::cerr<<e.what()<<"\n";
    return 2;
}
#endif
