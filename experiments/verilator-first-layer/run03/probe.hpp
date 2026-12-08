#include "Vobserved_decoder___024root.h"
#include "Vobserved_decoder__Syms.h"
#include <CommonCrypto/CommonDigest.h>
#include <chrono>
#include <ctime>
struct DiagnosticDone {};
struct Transcript {
    CC_SHA256_CTX sha;
    std::array<uint32_t,8192> words;
    unsigned count=0;
    Transcript(){CC_SHA256_Init(&sha);}
    void flush(){CC_SHA256_Update(&sha,words.data(),count*4);count=0;}
    void put(uint32_t x){if(count==words.size())flush();words[count++]=x;}
    void header(uint64_t cycle,unsigned lane,unsigned type){
        put(cycle);put(cycle>>32);put((lane<<8)|type);
    }
    void finish(){
        flush();unsigned char digest[CC_SHA256_DIGEST_LENGTH];CC_SHA256_Final(digest,&sha);
        const char* hex="0123456789abcdef";for(auto v:digest)std::cout<<hex[v>>4]<<hex[v&15];
    }
};
static Transcript bus_hash;
struct RowOracle {
    std::vector<uint32_t> words;std::array<unsigned,4> count{};unsigned winner=0;
    RowOracle(){
        words.resize(262144);
        std::ifstream src("scores.bin",std::ios::binary);
        require(bool(src.read(reinterpret_cast<char*>(words.data()),words.size()*4)),"score fixture");
        float best=-std::numeric_limits<float>::infinity();
        for(unsigned i=0;i<words.size();++i){
            float f;std::memcpy(&f,&words[i],4);
            if(f>best){best=f;winner=i;}
        }
    }
    void accept(unsigned lane,unsigned id,unsigned bits){
        if(id!=65536*lane+count[lane] || bits!=words.at(id)){
            throw std::runtime_error("LM score lane="+std::to_string(lane)+" row="+std::to_string(id)
                +" got="+std::to_string(bits)+" want="+std::to_string(words.at(id)));
        }
        ++count[lane];
    }
};
static const auto started=std::chrono::steady_clock::now();
static const auto cpu_start=std::clock();
static void stamp(const char* phase,unsigned cycle){
    std::cout<<"L2TIME,"<<phase<<","<<cycle<<","
             <<std::chrono::duration<double>(std::chrono::steady_clock::now()-started).count()<<","
             <<double(std::clock()-cpu_start)/CLOCKS_PER_SEC<<"\n";
}
