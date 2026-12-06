# KHC1 routed image

On the KV260 K26 commercial module, Vivado 2022.2 build 3671981 routed the KHC1 dual-HP shell at a 5.000 ns generated clock. Setup WNS was +0.122 ns and hold WHS was +0.012 ns. Both total negative slacks were zero. All 10,307 routable nets completed and DRC reported zero violations. The integrated image used 5,983 CLB LUTs, 4,744 CLB registers, four block RAM tiles and no DSP blocks.

The build staged the files in `sources.sha256` from Git commit `ff5e22bc62e9ae0bca3070e709394c7a2f2db090`. The source tar SHA-256 was `156e94082e41860ec29e55c6d65f55b4d08e00a11248d3025659dd2593f2b542`. The physical fabric clock uses PL0 × 12 / 6. The starter reference was configured for nominal 100 MHz. For the on-board cycle conversion, read the actual Linux clock rate at test time.

Reproduce using the repository's build entry point on a supported Linux Vivado installation, then compare the objective checks and archive the newly generated firmware digests. Vivado bitstream headers include build dates.

```sh
designs/kv260_hp_bench/fpga/build.sh /absolute/kv260-board-repo /absolute/fresh-build kv260-q8-row
```

The prior design snapshot `b5e3f0d` stopped in block-design validation. The board preset supplied a 99,999,001 Hz reference while the clock wizard's metadata specified 100,000,000 Hz. This candidate propagates the PS clock metadata into the clock wizard. Exact source identities, the raw Xilinx reports, and firmware checksums accompany this note. The separate board acceptance measures actual Linux DMA transfers and Gemma decode.
