#include "oracle.h"
#include <array>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>

int main(int argc,char** argv) {
    if(argc!=4)return 2;
    std::ifstream weights(argv[1],std::ios::binary),query(argv[2],std::ios::binary);
    std::ofstream scores(argv[3],std::ios::binary);
    std::array<uint8_t,688> activation;
    std::array<uint8_t,680> row;
    if(!query.read(reinterpret_cast<char*>(activation.data()),activation.size()))return 2;
    float best=-std::numeric_limits<float>::infinity();
    unsigned winner=0;
    for(unsigned id=0;id<262144;++id) {
        if(!weights.read(reinterpret_cast<char*>(row.data()),row.size()))return 2;
        const float f=oracle_f(row.data(),activation.data());
        if(!std::isfinite(f))return 2;
        const uint32_t bits=bits_of(f);
        scores.write(reinterpret_cast<const char*>(&bits),4);
        if(f>best){best=f;winner=id;}
    }
    if(!scores || weights.peek()!=EOF)return 2;
    std::cout<<winner<<" "<<bits_of(best)<<"\n";
}
