// Each HP owns one contiguous 44,564,480-byte portion of arena 3.
// Exercise physical byte addresses using two independent pack/decode loops.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <stdexcept>
#include <vector>

using Byte = uint8_t;
using Row = std::array<Byte, 680>;
constexpr int ports = 4, rows = 65536, hi = 360, lo = 320;
using Arena = std::vector<Byte>;
static size_t quarter(int id) { return size_t(id / rows) * rows * (hi + lo); }

static Arena pack(const Arena& plain) {
    Arena result(plain.size());
    for (int port = 0; port < ports; ++port) {
        Byte* h = result.data() + quarter(port * rows);
        Byte* l = h + rows * hi;
        const Byte* src = plain.data() + quarter(port * rows);
        for (int block = 0; block < rows * 20; ++block) {
            *h++ = *src++;
            *h++ = *src++;
            for (int i = 0; i < 16; ++i) {
                const unsigned even = *src++, odd = *src++;
                *h++ = (even >> 4) | (odd & 240);
                *l++ = (even & 15) | (odd << 4);
            }
        }
    }
    return result;
}

// Read complete DDR lines then select requested bytes, including the leading
// partial line, through the final byte of the row. Check every AR geometry.
static void fetch(const Arena& arena, size_t address, int bytes, Byte* out) {
    while (bytes > 0) {
        const size_t line = address & ~size_t(255);
        const size_t skip = address - line;
        if (line + 256 > arena.size() || line / 4096 != (line + 255) / 4096)
            throw std::runtime_error("invalid burst");
        std::array<Byte, 256> rdata;
        std::copy_n(arena.data() + line, 256, rdata.data());
        const int take = std::min(bytes, int(256 - skip));
        std::copy_n(rdata.data() + skip, take, out);
        out += take;
        address += take;
        bytes -= take;
    }
}

static Row lookup(const Arena& arena, int id) {
    if (id < 0 || id >= ports * rows) throw std::runtime_error("invalid token");
    std::array<Byte, hi> h;
    std::array<Byte, lo> l;
    const int local = id % rows;
    fetch(arena, quarter(id) + hi * local, hi, h.data());
    fetch(arena, quarter(id) + rows * hi + lo * local, lo, l.data());
    Row row;
    for (int b = 0; b < 20; ++b) {
        std::copy_n(h.data()+b*18, 2, row.data()+b*34);
        for (int i = 0; i < 32; ++i) {
            const int shift = 4 * (i % 2);
            const Byte a = (h[b*18+2+i/2] >> shift) & 15;
            const Byte z = (l[b*16+i/2] >> shift) & 15;
            row[b*34+2+i] = (a << 4) | z;
        }
    }
    return row;
}

int main(int argc, char** argv) {
    if (argc != 4) throw std::runtime_error("usage: layout gguf offset packed-output");
    std::ifstream src(argv[1], std::ios::binary);
    Arena plain(size_t(ports)*rows*680);
    src.seekg(std::stoull(argv[2]));
    if (!src.read(reinterpret_cast<char*>(plain.data()), plain.size())) throw std::runtime_error("GGUF read");
    Arena packed = pack(plain);
    const std::array<int, 5> mutation_offsets = {0,1,2,17,359};
    int checked = 0, detected = 0, mismatches = 0;
    std::array<std::array<int,3>,4> page_split{};
    for (int id = 0; id < ports * rows; ++id) {
        const size_t base = quarter(id);
        const int local = id % rows;
        const size_t ha = base + local * hi, la = base + rows * hi + local * lo;
        const auto original = plain.data() + size_t(id)*680;
        Row old;
        fetch(plain, size_t(id)*680, 680, old.data());
        Row reconstructed = lookup(packed, id);
        if (std::memcmp(original, old.data(), 680) || old != reconstructed)
            throw std::runtime_error("embedding mismatch");
        for (int p = 0; p < 3; ++p) {
            const size_t address = (p==0 ? size_t(id)*680 : p==1 ? ha : la);
            const int len = (p==0 ? 680 : p==1 ? hi : lo);
            page_split[id/rows][p] += (address / 4096 != (address + len - 1) / 4096);
        }
        // Rotate corruption over all rows, scales, first/last high/low records,
        // and low or high bits. Every mutated lookup must differ.
        const size_t target = id % 7 < 5 ? ha + mutation_offsets[id % 7] : la + (id % 7 == 5 ? 0 : lo-1);
        packed[target] ^= 1 << (id % 8);
        detected += lookup(packed, id) != old;
        packed[target] ^= 1 << (id % 8);
        ++checked;
        if (local == 0 || local == rows-1) {
            const auto wrong = lookup(packed,(id + rows) % (ports * rows));
            mismatches += wrong != old;
        }
    }
    if (detected != checked || mismatches != 8) throw std::runtime_error("mutation escaped detection");
    std::ofstream dst(argv[3],std::ios::binary);
    if (!dst.write(reinterpret_cast<const char*>(packed.data()), packed.size())) throw std::runtime_error("packed write");
    std::printf("{\"rows\":%d,\"pack_bytes\":%zu,\"mutation_detected\":%d,\"wrong_quarter_detected\":%d,\"page_split_rows_plain_hi_lo\":[",checked,packed.size(),detected,mismatches);
    for (int p=0;p<ports;++p) std::printf("%s[%d,%d,%d]",p?",":"",page_split[p][0],page_split[p][1],page_split[p][2]);
    std::puts("]}");
}
