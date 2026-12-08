#pragma once

#include "Vobserved_decoder.h"
#include "verilated.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <deque>
#include <exception>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <iterator>
#include <map>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

using Beat = std::array<uint8_t,16>;
using Command = std::array<uint32_t,15>;
using U64 = uint64_t;

static void require(bool ok,const std::string & reason) {
    if(!ok) throw std::runtime_error(reason);
}
static void require(bool ok,const char *reason) {
    if(!ok) throw std::runtime_error(reason);
}

struct Region {
    std::string name;
    uint32_t base=0, size=0;
    const uint8_t *rom=nullptr;
    std::vector<uint8_t> ram;
    std::vector<uint8_t> born;
};

class DDR {
    std::vector<Region> regions;
    struct WriteRecord { uint32_t address; uint16_t strobe; Beat bytes; };
    std::vector<WriteRecord> command_writes;
public:
    explicit DDR(const std::string & path) {
        std::ifstream in(path);
        std::string line;
        while(std::getline(in,line)) {
            Region area;
            std::istringstream entries(line);
            std::string file;
            std::getline(entries,area.name,'\t');
            std::getline(entries,file,'\t'); area.base=std::stoul(file);
            std::getline(entries,file,'\t'); area.size=std::stoul(file);
            std::getline(entries,file);
            require(area.size>0 && area.base%16==0,"Invalid region descriptor");
            if(file=="-") {
                area.ram.resize(area.size,0xa5);
                area.born.resize(area.size);
            } else {
                const int fd=open(file.c_str(),O_RDONLY);
                struct stat st{};
                require(fd>=0 && fstat(fd,&st)==0 && U64(st.st_size)==area.size,"Wrong resident image file size");
                void *p=mmap(nullptr,area.size,PROT_READ,MAP_PRIVATE,fd,0);
                close(fd);
                require(p!=MAP_FAILED,"Unable to map pinned memory image");
                area.rom=static_cast<const uint8_t *>(p);
            }
            regions.push_back(std::move(area));
        }
        require(regions.size()==7,"Expected all seven resident DDR regions");
        U64 end=0;
        for(const Region & reg:regions) {
            require(reg.base>=end && U64(reg.base)+reg.size<=0x80000000ull,"Overlapping or invalid DDR arena");
            end=U64(reg.base)+reg.size;
        }
    }
    ~DDR() { for(const Region & r:regions) if(r.rom) munmap(const_cast<uint8_t *>(r.rom),r.size); }
    uint32_t base(size_t i) const { return regions.at(i).base; }
    Region & region(uint32_t a,uint32_t len) {
        for(auto &p:regions) if(a>=p.base && U64(a)+len<=U64(p.base)+p.size) return p;
        throw std::runtime_error("Out-of-image DDR transaction at " + std::to_string(a));
    }
    void reset_scratch() {
        for(auto &p:regions) if(!p.rom) {
            std::fill(p.ram.begin(),p.ram.end(),0xa5);
            std::fill(p.born.begin(),p.born.end(),0);
        }
    }
    Beat read(uint32_t a,bool speculative_neighbor=false) {
        auto &p=region(a,16);
        const auto off=a-p.base;
        Beat b{};
        if(p.rom) std::memcpy(b.data(),p.rom+off,16);
        else {
            if(!speculative_neighbor && !std::all_of(p.born.begin()+off,p.born.begin()+off+16,[](uint8_t x){return x!=0;}))
                throw std::runtime_error("Read of unwritten DDR beat at "+std::to_string(a));
            std::memcpy(b.data(),p.ram.data()+off,16);
        }
        return b;
    }
    void seal_writes(std::ostream &out,uint32_t position,uint32_t pc) {
        // Simultaneous writes to different addresses may arrive in different
        // orders. Retain same-address order, address, byte lanes and data.
        std::stable_sort(command_writes.begin(),command_writes.end(),[](const auto &a,const auto &b){
            return a.address < b.address;
        });
        auto word=[&out](uint32_t n){for(unsigned b=0;b<4;++b)out.put(char(n>>(b*8)));};
        word(position);word(pc);word(uint32_t(command_writes.size()));
        for(const auto &w:command_writes){
            word(w.address);word(w.strobe);out.write(reinterpret_cast<const char*>(w.bytes.data()),16);
        }
        command_writes.clear();
        require(bool(out),"error writing per-descriptor physical writes");
    }
    void write(uint32_t a,const Beat &data,uint16_t strobe) {
        command_writes.push_back({a,strobe,{}});
        for(size_t i=0;i<16;++i)if(strobe&(1u<<i))command_writes.back().bytes[i]=data[i];
        auto &p=region(a,16);
        const auto off=a-p.base;
        require(!p.rom,"Attempt to write a pinned read-only model arena");
        for(size_t i=0;i<16;++i) if(strobe&(1u<<i)) {
            p.ram[off+i]=data[i];
            p.born[off+i]=1;
        }
    }
    void check(uint32_t a,const std::vector<uint8_t> & expected) {
        auto &p=region(a,expected.size());
        require(!p.rom,"Watching a write result in read-only model arena");
        const uint32_t off=a-p.base;
        for(size_t i=0;i<expected.size();++i)
            if(!p.born[off+i] || p.ram[off+i]!=expected[i])
                throw std::runtime_error("Watched DDR result mismatch at byte "+std::to_string(i));
    }
};

struct Burst {
    uint32_t address;
    unsigned remaining;
};
struct WriteBeat {
    Beat bits;
    uint16_t strobe;
    bool last;
};
struct ReadBeat {
    Beat bits;
    bool last;
    uint8_t response;
};
struct Window {
    uint32_t address;
    std::vector<uint8_t> bits;
};
struct Active {
    uint32_t op,index,position,token,epoch;
    uint64_t reads,writes,read_bursts,write_responses,start_cycle;
};
