#include "q40_gate.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <vector>
#ifdef __ARM_FEATURE_DOTPROD
#include <arm_neon.h>
#endif

constexpr int rows=262144, blocks=20, stride=680, port_rows=rows/2;
using I=std::int64_t;
struct Rank { I score=std::numeric_limits<I>::min(); int id=-1; };
struct Pair {
    std::array<Rank,2> ranks{};
    void offer(int id, I score) {
        for (auto& r:ranks) {
            if (score>r.score || (score==r.score && (r.id<0 || id<r.id))) {
                std::swap(id,r.id); std::swap(score,r.score);
            }
        }
    }
};
void need(bool test,const char* message) {if(!test)throw std::runtime_error(message);}
template<typename T>T read(std::istream& f) {
    T t{}; f.read(reinterpret_cast<char*>(&t),sizeof(T));need(f.good(),"short input");return t;
}
float scale(const uint8_t *d) {
    _Float16 h;std::memcpy(&h,d,2);return static_cast<float>(h);
}
int dot(const uint8_t* weights,const uint8_t* activation,int mask) {
#ifdef __ARM_FEATURE_DOTPROD
    auto w0=vreinterpretq_s8_u8(vandq_u8(vld1q_u8(weights),vdupq_n_u8(mask)));
    auto w1=vreinterpretq_s8_u8(vandq_u8(vld1q_u8(weights+16),vdupq_n_u8(mask)));
    auto a0=vld1q_s8(reinterpret_cast<const int8_t*>(activation));
    auto a1=vld1q_s8(reinterpret_cast<const int8_t*>(activation+16));
    return vaddvq_s32(vdotq_s32(vdotq_s32(vdupq_n_s32(0),w0,a0),w1,a1));
#else
    int z=0;for(int j=0;j<32;++j)z+=int(int8_t(weights[j]&mask))*int(int8_t(activation[j]));return z;
#endif
}
I term(double product,int integer_dot) {
    // Binary16 times binary16 times a <=20-bit exact dot fits binary64's 53-bit significand.
    return static_cast<I>(std::floor(product*integer_dot));
}
// One-time extrema over the pinned model guarantee a skipped row cannot hide a KHH overflow.
// 2^62 also reserves int64 headroom for midpoint ordering (lo + hi).
bool numeric_safe(const std::array<uint16_t,blocks>& maxima, const uint8_t* act) {
    unsigned __int128 abs_sum=0;
    for (int k=0;k<blocks;++k) {
        uint16_t h=maxima[k];
        auto p=act+k*34;
        uint16_t x;std::memcpy(&x,p,2);
        if ((h&0x7c00)==0x7c00 || (x&0x7c00)==0x7c00) return false;
        int sum_abs=0;for (int j=0;j<32;++j)sum_abs+=std::abs(int(int8_t(p[2+j])));
        double bound=std::ldexp(double(scale(reinterpret_cast<const uint8_t*>(&h)))*
            std::abs(double(scale(p)))*double(128*sum_abs),40);
        abs_sum+=static_cast<unsigned __int128>(std::ceil(bound));
    }
    return abs_sum<(static_cast<unsigned __int128>(1)<<62);
}
int main(int argc,char** argv) {
    if (argc==2 && std::string(argv[1])=="--selftest") {
        std::array<uint16_t,blocks> maxima{}; std::array<uint8_t,stride> act{};
        maxima.fill(0x2400); uint16_t one=0x2400, max_half=0x7bff;
        for (int k=0;k<blocks;++k){std::memcpy(act.data()+k*34,&one,2);std::memset(act.data()+k*34+2,127,32);}
        need(numeric_safe(maxima,act.data()),"ordinary finite case");
        maxima.fill(0x7c00);need(!numeric_safe(maxima,act.data()),"nonfinite model");
        maxima.fill(max_half); for(int k=0;k<blocks;++k)std::memcpy(act.data()+k*34,&max_half,2);
        need(!numeric_safe(maxima,act.data()),"unsafe prefix magnitude");
        uint16_t nan=0x7e00;std::memcpy(act.data(),&nan,2);need(!numeric_safe(maxima,act.data()),"activation NaN");
        std::array<uint16_t,blocks> zeros{};uint64_t radius; uint32_t token;
        need(q40_head_radius(zeros.data(),zeros.data(),&radius),"radius");
        auto cert=[&](bool ok,unsigned cov,I f,I s){return q40_head_winner(ok,cov,zeros.data(),zeros.data(),12,f,19,s,&token);};
        need(!cert(true,rows,5,5) && !cert(true,rows,2*radius,0),"failed tie/strict radius");
        need(cert(true,rows,2*radius+1,0) && token==12,"winner at threshold +1");
        need(!cert(false,rows,2*radius+1,0) && !cert(true,rows-1,2*radius+1,0),"epoch/coverage not rejected");
        Pair pair;pair.offer(11,40);pair.offer(9,40);pair.offer(10,40);
        need(pair.ranks[0].id==9 && pair.ranks[1].id==10,"tie order");
        std::cout<<"PASS finite guard, nonfinite model, NaN activation, overflow, tie order, strict 2R gate, input validity, missing coverage\n";
        return 0;
    }
    need(argc==3 || argc==7,"model.gguf cases.bin [bits group seed split]");
    std::vector<int> bits={3,4,5,6}, groupsizes={8,32,128}, seeds={0,2};
    std::string split="all";
    if(argc==7){
        int b=std::stoi(argv[3]),g=std::stoi(argv[4]),seed=std::stoi(argv[5]);split=argv[6];
        need(b>=3 && b<=7 && g>=8 && g<=256 && (g&(g-1))==0 &&
             (seed==0 || seed==2) && (split=="short"||split=="storage"||split=="all"),"invalid configuration");
        bits={b};groupsizes={g};seeds={seed};
    }
    std::ifstream weights(argv[1],std::ios::binary), cases(argv[2],std::ios::binary);
    std::vector<uint8_t> w(size_t(rows)*stride);
    weights.seekg(6527680);weights.read(reinterpret_cast<char*>(w.data()),w.size());need(weights.good(),"no weights");
    std::array<uint16_t,blocks> maxima{};
    for(int row=0; row<rows; ++row)for(int k=0;k<blocks;++k) {
        uint16_t half; std::memcpy(&half,w.data()+size_t(row)*stride+k*34,2);
        maxima[k]=std::max(maxima[k],static_cast<uint16_t>(half & 0x7fff));
    }
    std::cout<<"case,bits,group,seed,threshold,groups0,groups1,coarse_row_bytes,weight_bytes,activation_bytes,seed_bytes,ideal_dual_port_cycles,max_table_bytes,first,second,certified,first_q40,second_q40,reference_first,reference_first_q40,reference_second,reference_second_q40,checked_rows,certificate_radius,seed_reads0,seed_reads1,raw_row_bound_pass,arithmetic_safe,scan_coverage,certificate_id\n";
    for(int n=0;n<32;++n) {
        std::array<double,blocks> act_scale{};
        std::array<int,blocks> neg{},pos{};
        std::array<uint8_t,stride> a{};
        cases.read(reinterpret_cast<char*>(a.data()),a.size());
        need(numeric_safe(maxima,a.data()),"unsafe numeric envelope: exact head/CPU fallback required");
        std::array<uint16_t,blocks> activation_bits{};
        for(int k=0;k<blocks;++k) {
            std::memcpy(&activation_bits[k],&a[34*k],2);
            act_scale[k]=std::ldexp(double(scale(&a[34*k])),40);
            for(int j=0;j<32;++j){int v=int(int8_t(a[34*k+2+j]));neg[k]+=std::min(0,v);pos[k]+=std::max(0,v);}
        }
        std::array<Rank,2> gold{};
        for(auto& r:gold){r.id=read<int>(cases);r.score=read<I>(cases);}
        I radius=read<I>(cases);
        if((split=="short" && n>=16) || (split=="storage" && n<16))continue;
        std::vector<I> exact(rows);
        Pair reference;
        std::vector<std::vector<I>> upper(bits.size());
        for (auto& u:upper)u.resize(rows);
        std::vector<Pair> lower(bits.size()),mid(bits.size());
        for(int row=0;row<rows;++row) {
            const auto* base=w.data()+size_t(row)*stride;
            I score=0;
            std::array<I,4> lo{},hi{};
            for(int k=0;k<blocks;++k){
                auto* block=base+k*34;auto* act=&a[k*34+2];
                const double p=act_scale[k]*double(scale(block));
                score+=term(p,dot(block+2,act,255));
                for(size_t i=0;i<bits.size();++i){
                    int residual=(1<<(8-bits[i]))-1;
                    int coarse=dot(block+2,act,255^residual);
                    int l=coarse+residual*neg[k],h=coarse+residual*pos[k];
                    if(p<0)std::swap(l,h);
                    lo[i]+=term(p,l);hi[i]+=term(p,h);
                }
            }
            exact[row]=score;reference.offer(row,score);
            for(size_t i=0;i<bits.size();++i){
                need(lo[i]<=score && score<=hi[i],"escaped bound");
                lower[i].offer(row,lo[i]);mid[i].offer(row,lo[i]+hi[i]);upper[i][row]=hi[i];
            }
        }
        for(int j=0;j<2;++j)need(reference.ranks[j].id==gold[j].id && reference.ranks[j].score==gold[j].score,"archived top two diverged");
        uint64_t recomputed_radius=0;
        need(q40_head_radius(maxima.data(),activation_bits.data(),&recomputed_radius) &&
             recomputed_radius==static_cast<uint64_t>(radius),"certificate radius drift");
        for(size_t i=0;i<bits.size();++i)for(int group:groupsizes)for(int seed:seeds){
            I threshold=lower[i].ranks[1].score;
            std::array<int,2> seed_reads{};
            if(seed){ auto x=mid[i].ranks[0].id,y=mid[i].ranks[1].id;
                threshold=std::max(threshold,std::min(exact[x],exact[y]));
                seed_reads[x/port_rows]++;seed_reads[y/port_rows]++;
            }
            Pair found;std::array<int,2> groups{};
            for(int r=0;r<rows;r+=group){
                if(*std::max_element(upper[i].begin()+r,upper[i].begin()+r+group)<threshold)continue;
                groups[r/port_rows]++;for(int j=0;j<group;++j)found.offer(r+j,exact[r+j]);
            }
            for(int j=0;j<2;++j)need(gold[j].id==found.ranks[j].id && gold[j].score==found.ranks[j].score,"pruned a winner");
            uint32_t certified_id=0;
            need(q40_head_winner(true,rows,maxima.data(),activation_bits.data(),
                 found.ranks[0].id,found.ranks[0].score,found.ranks[1].id,found.ranks[1].score,&certified_id)
                 && int(certified_id)==gold[0].id,"native greedy fallback required");
            int cr=(40+80*bits[i]+15)/16*16;
            // Each random seed row spans exactly 43 aligned 16B beats, including the 8-byte aligned-down offset if odd.
            int seed_bytes=seed*688;
            // Two sequential barriers (after coarse and after seeding) prevent pooling port time across stages.
            I coarse_per_port=I(cr)*port_rows;
            I cycles=(coarse_per_port+688)/16+43*std::max(seed_reads[0],seed_reads[1])+
                I(std::max(groups[0],groups[1]))*group*stride/16;
            I weight_bytes=coarse_per_port*2+I(groups[0]+groups[1])*group*stride;
            std::cout<<n<<','<<bits[i]<<','<<group<<','<<seed<<','<<threshold<<','<<groups[0]<<','<<groups[1]<<','<<cr<<','<<weight_bytes<<",1376,"<<seed_bytes<<','<<cycles<<','<<8*rows/group<<','<<found.ranks[0].id<<','<<found.ranks[1].id<<",1,"<<found.ranks[0].score<<','<<found.ranks[1].score<<','
                     <<gold[0].id<<','<<gold[0].score<<','<<gold[1].id<<','<<gold[1].score<<','<<rows<<','<<radius<<','
                     <<seed_reads[0]<<','<<seed_reads[1]<<",1,1,"<<rows<<','<<certified_id<<'\n';
        }
    }
}
