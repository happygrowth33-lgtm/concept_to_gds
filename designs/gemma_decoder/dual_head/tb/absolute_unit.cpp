#include "absolute_service.hpp"
#include <array>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
static void require(bool b){if(!b)throw std::runtime_error("service contract failed");}
int main(int argc,char** argv)try{
    for(unsigned period:{5000u,6000u,8000u})for(unsigned rate:{6u,12u}){
        AbsoluteService s;s.configure(rate,period);s.reset(0);
        if(argc>1 && std::string(argv[1])=="latency")s.first_ps=24*period; // Fault: latency scales with clock.
        require(!s.read_due(123,192122) && s.read_due(123,192123));
        require(!s.b_due(9000,18000,113999) && s.b_due(9000,18000,114000));
        require(!s.b_due(18000,9000,113999) && s.b_due(18000,9000,114000));
        std::array<unsigned,8> count{};unsigned total=0;
        for(unsigned i=1;i<=1000;i++){
            unsigned grant=s.grants(i*period,255);
            if(argc>1 && std::string(argv[1])=="split")grant=255; // Fault: independent full-rate budgets.
            for(unsigned ch=0;ch<8;ch++)if(grant&(1u<<ch)){count[ch]++;total++;}
            require(16000ull*total<=uint64_t(i)*rate*period);
        }
        require(*std::max_element(count.begin(),count.end())-*std::min_element(count.begin(),count.end())<=1);
        require(total==uint64_t(1000)*rate*period/16000);
    }
    std::cout<<"PASS latency, W-before-AW and AW-before-W, aggregate ceiling and 8-way fair service\n";return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 2;}
