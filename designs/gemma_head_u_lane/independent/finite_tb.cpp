// Reuse only the original lane's ready/valid byte driver. The independent runner
// supplies synthetic inputs and expected IEEE bits without calling its score oracle.
#define main original_test_main
#include "../tb/tb.cpp"
#undef main
#include <fstream>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    std::ifstream vectors(argv[1]);
    std::string name;
    unsigned ws, xs, w, x, want_f, want_u, bad, transport;
    unsigned count = 0;
    while (vectors >> name >> std::hex >> ws >> xs >> w >> x >> want_f >> want_u >> bad >> transport) {
        std::vector<uint8_t> act(680), payload(2 * ROW);
        for (unsigned b = 0; b < 20; ++b) {
            act[b*34] = xs; act[b*34+1] = xs >> 8;
            std::fill_n(act.begin()+b*34+2,32,uint8_t(x));
            for (unsigned r=0;r<2;r++) {
                const unsigned stride=ROW/20;
                const unsigned start=r*ROW+b*stride;
                payload[start]=ws; payload[start+1]=ws>>8;
#ifdef PLAIN
                std::fill_n(payload.begin()+start+2,32,uint8_t(w));
#else
                const unsigned h=w>>4;
                std::fill_n(payload.begin()+start+2,16,uint8_t((h<<4)|h));
#endif
            }
        }
#ifdef PLAIN
        const unsigned want=want_f;
        const bool want_transport=false;
#else
        const unsigned want=want_u;
        const bool want_transport=transport;
#endif
        const long last=43+(payload.size()+15)/16-1;
        const auto result=run(act.data(),payload,2,200000,0.21,0.37,0xC010+count,transport?last:-1);
        const auto canon=[](uint32_t v){return (v&0x7fffffffU)?v:0;};
        bool ok=!result.timeout && result.rows_seen==2 && result.fault==bool(bad) &&
                result.transport==want_transport && result.ids==std::vector<uint32_t>({200000,200001});
        if(!bad)ok=ok && result.bits.size()==2 && canon(result.bits[0])==want &&
                         canon(result.bits[1])==want && result.best_id==200000 && canon(result.best_bits)==want;
        if(!ok) {
            fprintf(stderr,"FAIL %s want %08x observed %08x fault %d transport %d\n",name.c_str(),want,
                    result.bits.empty()?0:result.bits[0],result.fault,result.transport);
            return 1;
        }
        printf("PASS %s %08x\n",name.c_str(),want);
        ++count;
    }
    return vectors.eof() && count==13 ? 0:2;
}
